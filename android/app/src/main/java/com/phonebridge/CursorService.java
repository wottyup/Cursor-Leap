package com.phonebridge;

import android.app.Service;
import android.content.Intent;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.graphics.Color;
import android.graphics.PixelFormat;
import android.graphics.drawable.GradientDrawable;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.provider.Settings;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.graphics.Canvas;
import android.graphics.Paint;
import org.json.JSONObject;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.io.PrintWriter;
import java.io.OutputStreamWriter;

public class CursorService extends Service {
    static final Object CLIPBOARD_LOCK = new Object();
    private final Handler main = new Handler(Looper.getMainLooper());
    private volatile boolean running;
    private ServerSocket server;
    private WindowManager wm;
    private View cursor;
    private WindowManager.LayoutParams params;
    private int size = 36, color = Color.WHITE;
    private int x, y;
    private View focus;
    private WindowManager.LayoutParams focusParams;
    private int focusGeneration;
    @Override public void onCreate() {
        super.onCreate();
        if (!Settings.canDrawOverlays(this)) { stopSelf(); return; }
        if (android.os.Build.VERSION.SDK_INT >= 26) {
            NotificationManager notifications = (NotificationManager)getSystemService(NOTIFICATION_SERVICE);
            notifications.createNotificationChannel(new NotificationChannel("phonebridge", "键鼠跨屏连接", NotificationManager.IMPORTANCE_LOW));
            Notification notification = new Notification.Builder(this, "phonebridge")
                .setContentTitle("键鼠跨屏已连接").setSmallIcon(android.R.drawable.ic_menu_share).build();
            startForeground(9, notification);
        }
        wm = (WindowManager)getSystemService(WINDOW_SERVICE);
        running = true;
        new Thread(this::serve, "cursor-server").start();
    }
    private void serve() {
        try {
            server = new ServerSocket(27184, 1, InetAddress.getByName("127.0.0.1"));
            while (running) {
                try (Socket socket = server.accept(); BufferedReader in = new BufferedReader(new InputStreamReader(socket.getInputStream(), "UTF-8"));
                     PrintWriter out = new PrintWriter(new OutputStreamWriter(socket.getOutputStream(), "UTF-8"), true)) {
                    String line;
                    while (running && (line = in.readLine()) != null) {
                        JSONObject cmd = new JSONObject(line);
                        if (cmd.optString("type").equals("clipboard_get")) {
                            out.println(new JSONObject().put("type", "clipboard").put("value", getClipboard()).toString());
                        } else if (cmd.optString("type").equals("clipboard_take")) {
                            out.println(new JSONObject().put("type", "clipboard").put("value", takeClipboard()).toString());
                        } else if (cmd.optString("type").equals("clipboard_peek")) {
                            synchronized (CLIPBOARD_LOCK) {
                                android.content.SharedPreferences prefs = getSharedPreferences("bridge", MODE_PRIVATE);
                                out.println(new JSONObject().put("type", "clipboard").put("id", prefs.getString("clipboard_id", ""))
                                    .put("value", prefs.getString("clipboard", "")).toString());
                            }
                        } else if (cmd.optString("type").equals("clipboard_ack")) {
                            synchronized (CLIPBOARD_LOCK) {
                                android.content.SharedPreferences prefs = getSharedPreferences("bridge", MODE_PRIVATE);
                                if (cmd.optString("id").equals(prefs.getString("clipboard_id", ""))) {
                                    prefs.edit().remove("clipboard").remove("clipboard_id").commit();
                                }
                            }
                            out.println(new JSONObject().put("type", "ack").toString());
                        } else if (cmd.optString("type").equals("clipboard_set")) {
                            getSharedPreferences("bridge", MODE_PRIVATE).edit().putString("incoming_clipboard", cmd.optString("value")).commit();
                            out.println(new JSONObject().put("type", "ack").toString());
                        } else main.post(() -> apply(cmd));
                    }
                } catch (Exception ignored) { }
                if (cursor != null || focus != null) main.post(this::hide);
            }
        } catch (Exception ignored) { }
    }
    private void apply(JSONObject cmd) {
        String type = cmd.optString("type");
        if (type.equals("style")) {
            size = Math.max(16, Math.min(120, cmd.optInt("size", 36)));
            try { color = Color.parseColor(cmd.optString("color", "#FFFFFF")); } catch (IllegalArgumentException ignored) { color = Color.WHITE; }
            if (cursor != null) { style(); update(); }
        } else if (type.equals("move") || type.equals("enter")) {
            x = cmd.optInt("x"); y = cmd.optInt("y");
            if (cursor == null) {
                cursor = new View(this);
                params = new WindowManager.LayoutParams(size, size, WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                    WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS, PixelFormat.TRANSLUCENT);
                params.gravity = Gravity.TOP | Gravity.LEFT;
                style(); params.x = x - size / 2; params.y = y - size / 2;
                wm.addView(cursor, params);
            } else update();
        } else if (type.equals("focus")) {
            showFocus(cmd.optInt("x"), cmd.optInt("y"));
        } else if (type.equals("hide")) { hide(); hideFocus(); }
    }
    private String getClipboard() {
        android.content.SharedPreferences prefs = getSharedPreferences("bridge", MODE_PRIVATE);
        String fromPhone = prefs.getString("clipboard", "");
        if (!fromPhone.isEmpty()) return fromPhone;
        return prefs.getString("incoming_clipboard", "");
    }
    private String takeClipboard() {
        android.content.SharedPreferences prefs = getSharedPreferences("bridge", MODE_PRIVATE);
        String value = prefs.getString("clipboard", "");
        if (!value.isEmpty()) prefs.edit().remove("clipboard").commit();
        return value;
    }
    private void showFocus(int centerX, int centerY) {
        hideFocus();
        int generation = ++focusGeneration;
        int diameter = 220;
        android.graphics.Point display = new android.graphics.Point();
        wm.getDefaultDisplay().getRealSize(display);
        centerX = Math.max(diameter / 2, Math.min(display.x - diameter / 2, centerX));
        centerY = Math.max(diameter / 2, Math.min(display.y - diameter / 2, centerY));
        final float[] progress = {0f};
        focus = new View(this) {
            private final Paint shade = new Paint(3);
            @Override protected void onDraw(Canvas canvas) {
                float radius = diameter / 2f;
                shade.setColor(0xffffc642);
                shade.setStyle(Paint.Style.STROKE);
                shade.setStrokeWidth(9);
                canvas.drawCircle(radius, radius, radius - 50 + progress[0] * 32, shade);
                shade.setColor(0x88ffdd66);
                shade.setStrokeWidth(22);
                canvas.drawCircle(radius, radius, radius - 70 + progress[0] * 30, shade);
                shade.setStyle(Paint.Style.FILL);
            }
        };
        focusParams = new WindowManager.LayoutParams(diameter, diameter, WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
            PixelFormat.TRANSLUCENT);
        focusParams.gravity = Gravity.TOP | Gravity.LEFT;
        focusParams.x = centerX - diameter / 2; focusParams.y = centerY - diameter / 2;
        wm.addView(focus, focusParams);
        android.animation.ValueAnimator expand = android.animation.ValueAnimator.ofFloat(0f, 1f);
        expand.setDuration(280);
        expand.addUpdateListener(animation -> {
            progress[0] = (float)animation.getAnimatedValue();
            if (focus != null) focus.invalidate();
        });
        expand.start();
        main.postDelayed(() -> {
            if (focusGeneration == generation && focus != null) {
                focus.animate().alpha(0f).setDuration(220).withEndAction(this::hideFocus).start();
            }
        }, 500);
    }
    private void hideFocus() {
        ++focusGeneration;
        if (focus != null) { wm.removeView(focus); focus = null; }
    }
    private void style() {
        GradientDrawable shape = new GradientDrawable(); shape.setShape(GradientDrawable.OVAL);
        shape.setColor(color); shape.setStroke(Math.max(2, size / 12), Color.BLACK); cursor.setBackground(shape);
        params.width = size; params.height = size;
    }
    private void update() { params.x = x - size / 2; params.y = y - size / 2; wm.updateViewLayout(cursor, params); }
    private void hide() { if (cursor != null) { wm.removeView(cursor); cursor = null; } }
    @Override public int onStartCommand(Intent intent, int flags, int id) { return START_NOT_STICKY; }
    @Override public IBinder onBind(Intent intent) { return null; }
    @Override public void onDestroy() {
        running = false;
        try { if (server != null) server.close(); } catch (Exception ignored) { }
        hide(); hideFocus(); super.onDestroy();
    }
}
