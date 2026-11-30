package com.spoolsync.app

/** Spools still to tag: not archived and no tag linked yet. The rest count as done. */
fun spoolsToSetUp(spools: List<Spool>): List<Spool> = spools.filter { !it.archived && it.tagUid == null }

fun spoolsSetUp(spools: List<Spool>): List<Spool> = spools.filter { !it.archived && it.tagUid != null }

/** One spool gets [target] tags (one per flange, so the CFS reads it whichever slot it's in). */
class TagSetupProgress(val target: Int = 2) {
    private val uids = mutableListOf<String>()

    val written: List<String> get() = uids
    val done: Boolean get() = uids.size >= target

    /** True if this physical tag was already written in this session (the user is holding the same one). */
    fun alreadyWritten(uid: String): Boolean = uids.any { it.equals(uid, ignoreCase = true) }

    fun record(uid: String) {
        if (!alreadyWritten(uid)) uids.add(uid)
    }
}
