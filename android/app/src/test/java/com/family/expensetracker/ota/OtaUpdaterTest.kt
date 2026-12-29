package com.family.expensetracker.ota

import com.family.expensetracker.data.remote.OtaVersionDto
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class OtaUpdaterTest {

    @Test
    fun detectsNewerVersionCodeOnly() {
        val manifest = OtaVersionDto(
            versionCode = 3,
            versionName = "1.1.1",
            downloadUrl = "https://example.com/app-release.apk",
            sha256 = "abc",
            releaseNotes = "OTA release",
        )
        assertTrue(OtaUpdater.isUpdateAvailable(currentVersionCode = 2, manifest = manifest))
        assertFalse(OtaUpdater.isUpdateAvailable(currentVersionCode = 3, manifest = manifest))
        assertFalse(OtaUpdater.isUpdateAvailable(currentVersionCode = 4, manifest = manifest))
    }

    @Test
    fun computesKnownSha256HexDigest() {
        val digest = OtaUpdater.sha256Hex("hello".toByteArray(Charsets.UTF_8))
        assertEquals(
            "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824",
            digest,
        )
    }
}
