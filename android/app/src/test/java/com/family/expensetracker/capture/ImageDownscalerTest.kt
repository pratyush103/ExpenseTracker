package com.family.expensetracker.capture

import org.junit.Assert.assertEquals
import org.junit.Test

class ImageDownscalerTest {

    @Test
    fun downscalesLandscapePhotoTo2048LongEdge() {
        val (w, h) = ImageDownscaler.calculateTargetSize(4096, 3072)
        assertEquals(2048, w)
        assertEquals(1536, h)
    }

    @Test
    fun downscalesPortraitReceiptTo2048LongEdge() {
        val (w, h) = ImageDownscaler.calculateTargetSize(1500, 4000)
        assertEquals(768, w)
        assertEquals(2048, h)
    }

    @Test
    fun leavesSmallerImagesUnchanged() {
        val (w, h) = ImageDownscaler.calculateTargetSize(1280, 960)
        assertEquals(1280, w)
        assertEquals(960, h)
    }
}
