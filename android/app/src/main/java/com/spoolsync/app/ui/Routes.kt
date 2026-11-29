package com.spoolsync.app.ui

/** Nav graph routes. Build links with these helpers so a screen can't navigate to a route the graph lacks. */
object Routes {
    const val SPOOL = "spool/{id}"

    fun spool(id: Int): String = "spool/$id"
}
