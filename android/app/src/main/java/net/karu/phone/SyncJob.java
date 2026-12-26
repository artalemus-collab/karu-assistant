package net.karu.phone;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;

/** Runs Sync every 15 minutes (Android's shortest), on any network; kept across reboots. */
public class SyncJob extends JobService {
    private static final int PERIODIC = 1, NOW = 2;

    /** Never throws: a sync that can't be scheduled must not stop the talk screen from opening. */
    static void schedule(Context c) {
        try {
            JobScheduler js = c.getSystemService(JobScheduler.class);
            if (js.getPendingJob(PERIODIC) != null) return;
            js.schedule(new JobInfo.Builder(PERIODIC, new ComponentName(c, SyncJob.class))
                    .setPeriodic(15 * 60 * 1000L).setPersisted(true)
                    .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).build());
        } catch (RuntimeException ignored) {}
    }

    /** Everything, contacts and calendar too, as soon as there's a network ("Sync now" in Settings). */
    static void now(Context c) {
        try {
            c.getSystemService(JobScheduler.class).schedule(new JobInfo.Builder(NOW, new ComponentName(c, SyncJob.class))
                    .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).build());
        } catch (RuntimeException ignored) {}
    }

    @Override
    public boolean onStartJob(JobParameters params) {
        new Thread(() -> {
            Sync.run(this, params.getJobId() == NOW);
            jobFinished(params, false);
        }, "karu-sync").start();
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters params) { return true; }
}
