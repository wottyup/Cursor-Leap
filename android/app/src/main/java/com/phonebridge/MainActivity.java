package com.phonebridge;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.provider.Settings;
import android.net.Uri;
import android.content.ClipboardManager;
import android.content.ClipData;
import android.view.Gravity;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

public class MainActivity extends Activity {
    private TextView status;
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(40, 60, 40, 40);
        root.setGravity(Gravity.CENTER_HORIZONTAL);
        TextView info = new TextView(this);
        info.setText("键鼠跨屏 / wotty-Cursor-Leap\n\n键鼠控制由电脑端通过 ADB 完成。此 App 用于区域截图、分享、文字剪贴板中转和可选的找鼠标提示。找鼠标提示需要悬浮窗权限；无需开启无障碍服务。");
        info.setTextSize(18);
        root.addView(info);
        status = new TextView(this);
        status.setTextSize(18);
        status.setPadding(0, 30, 0, 16);
        root.addView(status);
        Button overlay = new Button(this);
        overlay.setText("开启找鼠标提示服务");
        overlay.setOnClickListener(v -> {
            if (!Settings.canDrawOverlays(this)) startActivity(new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:" + getPackageName())));
            else { startService(new Intent(this, CursorService.class)); status.setText("提示服务已启动，请在电脑端连接"); }
        });
        root.addView(overlay);
        Button copy = new Button(this);
        copy.setText("复制手机文字供电脑读取");
        copy.setOnClickListener(v -> {
            ClipboardManager clipboard = (ClipboardManager)getSystemService(CLIPBOARD_SERVICE);
            if (clipboard == null) { status.setText("无法读取手机剪贴板"); return; }
            ClipData data = clipboard.getPrimaryClip();
            if (data == null || data.getItemCount() == 0) { status.setText("手机剪贴板没有文字"); return; }
            CharSequence value = data.getItemAt(0).coerceToText(this);
            synchronized (CursorService.CLIPBOARD_LOCK) {
                getSharedPreferences("bridge", MODE_PRIVATE).edit().putString("clipboard", value == null ? "" : value.toString())
                    .putString("clipboard_id", java.util.UUID.randomUUID().toString()).commit();
            }
            startForegroundService(new Intent(this, CursorService.class));
            status.setText("已准备发送，请返回电脑后粘贴；传输失败时文字会保留");
        });
        root.addView(copy);
        Button paste = new Button(this);
        paste.setText("把电脑文字放入手机剪贴板");
        paste.setOnClickListener(v -> {
            String incomingText = getSharedPreferences("bridge", MODE_PRIVATE).getString("incoming_clipboard", "");
            if (incomingText.isEmpty()) { status.setText("电脑还没有发送文字"); return; }
            ClipboardManager clipboard = (ClipboardManager)getSystemService(CLIPBOARD_SERVICE);
            if (clipboard == null) { status.setText("无法写入手机剪贴板"); return; }
            clipboard.setPrimaryClip(ClipData.newPlainText("键鼠跨屏", incomingText));
            getSharedPreferences("bridge", MODE_PRIVATE).edit().remove("incoming_clipboard").apply();
            status.setText("电脑文字已复制到手机剪贴板");
        });
        root.addView(paste);
        setContentView(root);
        getExternalFilesDir(null);
    }

    @Override protected void onResume() {
        super.onResume();
        boolean overlay = Settings.canDrawOverlays(this);
        status.setText(overlay ? "悬浮窗权限：已开启，可启动提示服务" : "悬浮窗权限：未开启");
        status.setTextColor(overlay ? 0xff167045 : 0xffb34125);
    }
}
