package com.spoolsync.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class NewSpoolFormTest {
    @Test
    fun validColourAndGramsReturnsNull() {
        assertNull(validateNewSpool("#FFFFFF", "1000"))
    }

    @Test
    fun lowercaseColourIsAccepted() {
        assertNull(validateNewSpool("#e53935", "12.5"))
    }

    @Test
    fun missingHashIsRejected() {
        assertEquals("Colour must be #RRGGBB", validateNewSpool("FFFFFF", "1000"))
    }

    @Test
    fun shortColourIsRejected() {
        assertEquals("Colour must be #RRGGBB", validateNewSpool("#FFF", "1000"))
    }

    @Test
    fun zeroGramsIsRejected() {
        assertEquals("Grams must be a positive number", validateNewSpool("#FFFFFF", "0"))
    }

    @Test
    fun negativeGramsAreRejected() {
        assertEquals("Grams must be a positive number", validateNewSpool("#FFFFFF", "-5"))
    }

    @Test
    fun nonNumericGramsAreRejected() {
        assertEquals("Grams must be a positive number", validateNewSpool("#FFFFFF", "abc"))
    }
}
