package com.family.expensetracker.data.remote

import android.content.Context
import com.family.expensetracker.data.local.SecurePrefs
import kotlinx.serialization.json.Json
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.ResponseBody
import retrofit2.Response
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.Body
import retrofit2.http.GET
import retrofit2.http.Header
import retrofit2.http.PATCH
import retrofit2.http.POST
import retrofit2.http.Path
import retrofit2.http.Query
import java.util.concurrent.TimeUnit

interface ExpenseApiService {
    @POST("api/ingest")
    suspend fun ingest(@Body request: IngestRequestDto): IngestResponseDto

    @POST("api/ingest/batch")
    suspend fun ingestBatch(@Body request: BatchIngestRequestDto): BatchIngestResponseDto

    @GET("api/accounts")
    suspend fun getAccounts(
        @Header("If-None-Match") ifNoneMatch: String? = null,
    ): Response<List<AccountDto>>

    @POST("api/accounts")
    suspend fun createAccount(@Body request: CreateAccountRequestDto): AccountDto

    @GET("api/categories")
    suspend fun getCategories(
        @Header("If-None-Match") ifNoneMatch: String? = null,
    ): Response<List<CategoryDto>>

    @GET("api/expenses/pending")
    suspend fun getPending(): List<StagedTransactionDto>

    @GET("api/expenses/recent")
    suspend fun getRecent(
        @Query("limit") limit: Int = 50,
        @Query("offset") offset: Int = 0,
        @Query("fy") fy: String? = null,
        @Query("month") month: String? = null,
        @Query("start_date") startDate: String? = null,
        @Query("end_date") endDate: String? = null,
        @Query("category") category: String? = null,
        @Query("payer") payer: String? = null,
        @Query("q") q: String? = null,
        @Query("sort_by") sortBy: String = "date",
        @Query("sort_dir") sortDir: String = "desc",
    ): List<StagedTransactionDto>

    @GET("api/expenses/uploads")
    suspend fun getUploads(
        @Query("limit") limit: Int = 100,
    ): List<UploadHistoryItemDto>

    @GET("api/expenses/uploads/{rawEventId}/file")
    suspend fun downloadUploadFile(
        @Path("rawEventId") rawEventId: String,
    ): Response<ResponseBody>

    @GET("api/config")
    suspend fun getConfig(): AppConfigDto

    @GET("api/expenses/{txId}")
    suspend fun getExpense(@Path("txId") txId: String): StagedTransactionDto

    @POST("api/expenses/{txId}/documents")
    suspend fun attachDocument(
        @Path("txId") txId: String,
        @Body request: AttachDocumentRequestDto,
    ): StagedTransactionDto

    @PATCH("api/expenses/{txId}")
    suspend fun patchExpense(
        @Path("txId") txId: String,
        @Body patch: ExpensePatchDto,
    ): StagedTransactionDto

    @GET("api/summary")
    suspend fun getSummary(
        @Query("month") month: String? = null,
        @Query("fy") fy: String? = null,
        @Query("start_date") startDate: String? = null,
        @Query("end_date") endDate: String? = null,
        @Query("payer") payer: String? = null,
    ): SummaryDto

    @GET("api/ota/version")
    suspend fun getOtaVersion(): OtaVersionDto
}

object ApiClientFactory {
    private val json = Json {
        ignoreUnknownKeys = true
        encodeDefaults = true
    }

    fun create(context: Context): ExpenseApiService? {
        val prefs = SecurePrefs(context)
        if (!prefs.isConfigured()) return null
        val baseUrl = if (prefs.apiBaseUrl.endsWith("/")) prefs.apiBaseUrl else "${prefs.apiBaseUrl}/"

        val client = OkHttpClient.Builder()
            .connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(30, TimeUnit.SECONDS)
            .addInterceptor { chain ->
                val req = chain.request().newBuilder()
                    .header("Authorization", "Bearer ${prefs.bearerToken}")
                    .build()
                chain.proceed(req)
            }
            .build()

        return Retrofit.Builder()
            .baseUrl(baseUrl)
            .client(client)
            .addConverterFactory(json.asConverterFactory("application/json".toMediaType()))
            .build()
            .create(ExpenseApiService::class.java)
    }
}
