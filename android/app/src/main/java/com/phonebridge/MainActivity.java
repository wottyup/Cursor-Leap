package com.phonebridge;

import android.app.Activity;
import android.os.Bundle;
import android.view.Gravity;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

public class MainActivity extends Activity {
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        int padding = (int)(24 * getResources().getDisplayMetrics().density);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(padding, padding, padding, padding);
        root.setGravity(Gravity.START);
        TextView title = new TextView(this);
        title.setText("键鼠跨屏 · 截图辅助");
        title.setTextSize(24);
        title.setTextColor(0xff1e293b);
        root.addView(title);
        TextView info = new TextView(this);
        info.setText("用电脑上的 F9 发起手机区域截图。\n\n"
            + "1. 在电脑端连接手机，并将鼠标切入手机。\n\n"
            + "2. 打开要截图的页面，按 F9。\n\n"
            + "3. 拖动框选区域，松开后保存到手机，同时复制到电脑剪贴板。\n\n"
            + "Android 10 及以上可通过截图预览分享图片，按 Esc 可取消框选。\n\n"
            + "安装后即可返回其他应用，无需一直打开此页面。截图不需要悬浮窗或无障碍权限。");
        info.setTextSize(18);
        info.setTextColor(0xff475569);
        info.setPadding(0, padding, 0, 0);
        info.setLineSpacing(0, 1.15f);
        root.addView(info);
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.addView(root);
        setContentView(scroll);
    }
}
