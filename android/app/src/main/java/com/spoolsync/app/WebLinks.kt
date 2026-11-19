package com.spoolsync.app

fun webSpoolUrl(base: String, id: String): String {
    val trimmed = base.trimEnd('/')
    return "$trimmed/spools.html#spool-$id"
}
