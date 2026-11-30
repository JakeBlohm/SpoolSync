package com.spoolsync.app.ui

/** Nav graph routes. Build links with these helpers so a screen can't navigate to a route the graph lacks. */
object Routes {
    const val SPOOL = "spool/{id}"
    const val WRITE = "write/{id}"
    const val SCAN = "scan"
    const val SETUP = "setup"

    fun spool(id: Int): String = "spool/$id"
    fun write(id: Int): String = "write/$id"
}
