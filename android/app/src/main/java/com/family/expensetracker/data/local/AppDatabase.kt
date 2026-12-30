package com.family.expensetracker.data.local

import androidx.room.Dao
import androidx.room.Database
import androidx.room.Entity
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.PrimaryKey
import androidx.room.Query
import androidx.room.Room
import androidx.room.RoomDatabase
import androidx.room.Transaction
import androidx.room.migration.Migration
import androidx.sqlite.db.SupportSQLiteDatabase
import android.content.Context
import kotlinx.coroutines.flow.Flow

@Entity(tableName = "pending_captures")
data class PendingCaptureEntity(
    @PrimaryKey(autoGenerate = true) val id: Long = 0,
    val sourceChannel: String,
    val senderOrOrigin: String = "",
    val rawText: String = "",
    val timestampIst: String,
    val localFilePath: String? = null,
    val mimeType: String? = null,
    val fileName: String? = null,
    val accountHint: String? = null,
    val payerHint: String? = null,
    val categoryHint: String? = null,
    val amountHint: Double? = null,
    val noteOverride: String? = null,
    val uploaded: Boolean = false,
    val retryCount: Int = 0,
    val isBackfill: Boolean = false,
    val deduplicateUpfront: Boolean = true,
)

@Entity(tableName = "cached_accounts")
data class CachedAccountEntity(
    @PrimaryKey val accountId: String,
    val displayName: String,
    val owner: String,
    val paymentMode: String,
    val priorityRank: Int,
)

@Entity(tableName = "cached_categories")
data class CachedCategoryEntity(
    @PrimaryKey val categoryId: String,
    val categoryName: String,
    val colorKey: String,
    val lightHex: String,
    val darkHex: String,
)

@Dao
interface CaptureDao {
    @Insert
    suspend fun insert(entity: PendingCaptureEntity): Long

    @Query("SELECT * FROM pending_captures WHERE uploaded = 0 ORDER BY id ASC")
    suspend fun getQueued(): List<PendingCaptureEntity>

    @Query("SELECT COUNT(*) FROM pending_captures WHERE uploaded = 0")
    fun observeQueuedCount(): Flow<Int>

    @Query(
        "SELECT * FROM pending_captures WHERE uploaded = 0 " +
            "AND sourceChannel IN ('SHARE_IMAGE', 'SHARE_PDF', 'SHARE_TEXT') ORDER BY id DESC"
    )
    fun observeQueuedUploads(): Flow<List<PendingCaptureEntity>>

    @Query(
        "SELECT COUNT(*) FROM pending_captures " +
            "WHERE senderOrOrigin = :sender AND rawText = :body AND substr(timestampIst, 1, 16) = :minuteBucket"
    )
    suspend fun countMatchingSms(sender: String, body: String, minuteBucket: String): Int

    @Query("UPDATE pending_captures SET uploaded = 1 WHERE id = :id")
    suspend fun markUploaded(id: Long)

    @Query("UPDATE pending_captures SET uploaded = 1 WHERE id IN (:ids)")
    suspend fun markUploadedBatch(ids: List<Long>)

    @Query("UPDATE pending_captures SET retryCount = retryCount + 1 WHERE id = :id")
    suspend fun incrementRetry(id: Long)

    @Query("DELETE FROM pending_captures WHERE uploaded = 1")
    suspend fun pruneUploaded()
}

@Dao
interface MetadataDao {
    @Query("SELECT * FROM cached_accounts ORDER BY priorityRank ASC")
    suspend fun getAccounts(): List<CachedAccountEntity>

    @Query("SELECT * FROM cached_accounts ORDER BY priorityRank ASC")
    fun observeAccounts(): Flow<List<CachedAccountEntity>>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertAccounts(accounts: List<CachedAccountEntity>)

    @Query("DELETE FROM cached_accounts")
    suspend fun clearAccounts()

    @Transaction
    suspend fun replaceAccounts(accounts: List<CachedAccountEntity>) {
        clearAccounts()
        upsertAccounts(accounts)
    }

    @Query("SELECT * FROM cached_categories")
    suspend fun getCategories(): List<CachedCategoryEntity>

    @Query("SELECT * FROM cached_categories")
    fun observeCategories(): Flow<List<CachedCategoryEntity>>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertCategories(categories: List<CachedCategoryEntity>)

    @Query("DELETE FROM cached_categories")
    suspend fun clearCategories()

    @Transaction
    suspend fun replaceCategories(categories: List<CachedCategoryEntity>) {
        clearCategories()
        upsertCategories(categories)
    }
}

@Database(
    entities = [PendingCaptureEntity::class, CachedAccountEntity::class, CachedCategoryEntity::class],
    version = 3,
    exportSchema = false,
)
abstract class AppDatabase : RoomDatabase() {
    abstract fun captureDao(): CaptureDao
    abstract fun metadataDao(): MetadataDao

    companion object {
        private val MIGRATION_2_3 = object : Migration(2, 3) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL(
                    "ALTER TABLE pending_captures ADD COLUMN deduplicateUpfront INTEGER NOT NULL DEFAULT 1"
                )
            }
        }

        @Volatile
        private var instance: AppDatabase? = null

        fun get(context: Context): AppDatabase =
            instance ?: synchronized(this) {
                instance ?: Room.databaseBuilder(
                    context.applicationContext,
                    AppDatabase::class.java,
                    "expense_tracker.db",
                ).addMigrations(MIGRATION_2_3).fallbackToDestructiveMigration().build().also { instance = it }
            }
    }
}
