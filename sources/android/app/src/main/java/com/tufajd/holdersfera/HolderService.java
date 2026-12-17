package com.tufajd.holdersfera;

import android.Manifest;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.IBinder;
import android.util.Log;

import androidx.core.app.NotificationCompat;
import androidx.core.content.ContextCompat;

import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

/** Держит Python-сервер живым в фоне и превращает события панели в уведомления. */
public class HolderService extends Service {

    private static final String TAG = "HolderSfera";
    private static final String ACTION_START = "com.tufajd.holdersfera.action.START";
    private static final String ACTION_STOP = "com.tufajd.holdersfera.action.STOP";
    private static final String CHANNEL_SERVICE = "holder_service";
    private static final String CHANNEL_EVENTS = "holder_events";
    private static final int NOTIF_SERVICE = 4101;
    private static final int NOTIF_PROBLEMS = 7100;

    private static final Map<Integer, String> lastStatus = new ConcurrentHashMap<>();
    private static int lastCritical;

    private volatile boolean ensuring;

    static void start(Context context) {
        Intent intent = new Intent(context, HolderService.class).setAction(ACTION_START);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            ContextCompat.startForegroundService(context, intent);
        } else {
            context.startService(intent);
        }
    }

    static void ensureChannels(Context context) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) {
            return;
        }
        NotificationManager nm = (NotificationManager) context.getSystemService(NOTIFICATION_SERVICE);
        if (nm == null) {
            return;
        }
        NotificationChannel service = new NotificationChannel(
                CHANNEL_SERVICE, "Сервер Holder", NotificationManager.IMPORTANCE_LOW);
        service.setDescription("Постоянное уведомление о работе встроенного сервера");
        service.setShowBadge(false);
        NotificationChannel events = new NotificationChannel(
                CHANNEL_EVENTS, "События Holder", NotificationManager.IMPORTANCE_DEFAULT);
        events.setDescription("Статусы аккаунтов и критические проблемы");
        nm.createNotificationChannel(service);
        nm.createNotificationChannel(events);
    }

    @Override
    public void onCreate() {
        super.onCreate();
        ensureChannels(this);
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && ACTION_STOP.equals(intent.getAction())) {
            stopForeground(true);
            stopSelf();
            android.os.Process.killProcess(android.os.Process.myPid());
            return START_NOT_STICKY;
        }
        startForeground(NOTIF_SERVICE, buildServiceNotification(this));
        ensureBackend();
        return START_NOT_STICKY;
    }

    @Override
    public void onDestroy() {
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    private void ensureBackend() {
        if (ensuring) {
            return;
        }
        ensuring = true;
        final Context context = getApplicationContext();
        new Thread(() -> {
            try {
                Backend.ensureStarted(context);
            } catch (Throwable t) {
                Log.e(TAG, "service backend start failed", t);
            } finally {
                ensuring = false;
            }
        }, "holder-service-start").start();
    }

    private static Notification buildServiceNotification(Context context) {
        Backend.Config cfg = Backend.readConfig(context);
        String text = cfg.embedded
                ? "Сервер работает · " + cfg.baseUrl()
                : "Панель: " + cfg.baseUrl();

        Intent open = new Intent(context, MainActivity.class);
        open.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent openPi = PendingIntent.getActivity(context, 1, open,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);

        Intent stop = new Intent(context, HolderService.class).setAction(ACTION_STOP);
        PendingIntent stopPi = PendingIntent.getService(context, 2, stop,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);

        return new NotificationCompat.Builder(context, CHANNEL_SERVICE)
                .setSmallIcon(android.R.drawable.stat_notify_sync)
                .setContentTitle("Holder Sfera")
                .setContentText(text)
                .setContentIntent(openPi)
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .setPriority(NotificationCompat.PRIORITY_LOW)
                .addAction(0, "Остановить", stopPi)
                .build();
    }

    static void handlePanelEvent(Context context, String event, int id, String status,
                                 String label, int total, int critical, String severity) {
        if (event == null) {
            return;
        }
        if ("account.status_changed".equals(event)) {
            if (status == null || status.isEmpty()) {
                return;
            }
            if ("ok".equals(status) || "risk".equals(status)) {
                lastStatus.remove(id);
                return;
            }
            String previous = lastStatus.put(id, status);
            if (status.equals(previous)) {
                return;
            }
            String title = label == null || label.trim().isEmpty()
                    ? "Аккаунт #" + id
                    : label.trim();
            String human;
            switch (status) {
                case "banned":
                    human = "забанен";
                    break;
                case "unauthorized":
                    human = "сессия недействительна";
                    break;
                default:
                    human = status;
                    break;
            }
            notifyEvent(context, 5000 + Math.max(id, 0), title, "Статус: " + human);
        } else if ("problems.changed".equals(event)) {
            if (critical <= 0) {
                lastCritical = 0;
                return;
            }
            if (critical <= lastCritical) {
                lastCritical = critical;
                return;
            }
            lastCritical = critical;
            String text = total > critical
                    ? "Критических: " + critical + " из " + total
                    : "Критических: " + critical;
            notifyEvent(context, NOTIF_PROBLEMS, "Критические проблемы", text);
        }
    }

    private static void notifyEvent(Context context, int id, String title, String text) {
        if (!context.getSharedPreferences(Backend.PREFS, Context.MODE_PRIVATE)
                .getBoolean("notify_events", true)) {
            return;
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
                && ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) {
            return;
        }
        ensureChannels(context);

        Intent open = new Intent(context, MainActivity.class);
        open.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent openPi = PendingIntent.getActivity(context, 10 + id, open,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);

        Notification notification = new NotificationCompat.Builder(context, CHANNEL_EVENTS)
                .setSmallIcon(android.R.drawable.stat_notify_error)
                .setContentTitle(title)
                .setContentText(text)
                .setStyle(new NotificationCompat.BigTextStyle().bigText(text))
                .setContentIntent(openPi)
                .setAutoCancel(true)
                .setPriority(NotificationCompat.PRIORITY_DEFAULT)
                .build();

        NotificationManager nm = (NotificationManager) context.getSystemService(NOTIFICATION_SERVICE);
        if (nm != null) {
            nm.notify(id, notification);
        }
    }
}
