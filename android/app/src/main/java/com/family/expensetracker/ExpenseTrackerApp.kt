package com.family.expensetracker

import android.app.Application
import com.family.expensetracker.data.worker.MetadataSyncWorker
import com.family.expensetracker.notification.ClarificationNotifier

class ExpenseTrackerApp : Application() {
    override fun onCreate() {
        super.onCreate()
        ClarificationNotifier.ensureChannel(this)
        MetadataSyncWorker.enqueue(this)
    }
}
