package com.phonebridge;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.GestureDescription;
import android.graphics.Color;
import android.graphics.Path;
import android.graphics.PixelFormat;
import android.graphics.Point;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;
import org.json.JSONObject;
import java.io.*;
import java.net.*;

public class BridgeService extends AccessibilityService {
    private final Handler main = new Handler(Looper.getMainLooper());
    private volatile boolean running;
    private ServerSocket server;
    private WindowManager wm;
    private View cursor;
    private WindowManager.LayoutParams params;
    private int width, height;
    private float x, y, downX, downY;
    private long downTime;
    private boolean pressed;
    private int cursorSize = 36;
    private int cursorColor = Color.WHITE;

    @Override protected void onServiceConnected() {
        wm = (WindowManager) getSystemService(WINDOW_SERVICE);
        Point size = new Point();
        wm.getDefaultDisplay().getRealSize(size);
        width = size.x; height = size.y;
        running = true;
        new Thread(this::serve, "phone-bridge-server").start();
    }
    private void serve() {
        try {
            server = new ServerSocket(27183, 1, InetAddress.getByName("127.0.0.1"));
            while (running) {
                try (Socket socket = server.accept();
                     BufferedReader reader = new BufferedReader(new InputStreamReader(socket.getInputStream(), "UTF-8"));
                     PrintWriter out = new PrintWriter(new OutputStreamWriter(socket.getOutputStream(), "UTF-8"), true)) {
                    out.println(new JSONObject().put("width", width).put("height", height).toString());
                    String line;
                    while (running && (line = reader.readLine()) != null) {
                        JSONObject command = new JSONObject(line);
                        main.post(() -> handle(command));
                    }
                } catch (Exception ignored) { }
                main.post(this::hideCursor);
            }
        } catch (IOException ignored) { }
    }
    private void handle(JSONObject c) {
        String type = c.optString("type");
        if (type.equals("move")) {
            x = Math.max(0, Math.min(width - 1, (float)c.optDouble("x")));
            y = Math.max(0, Math.min(height - 1, (float)c.optDouble("y")));
            showCursor();
        } else if (type.equals("style")) {
            cursorSize = Math.max(16, Math.min(120, c.optInt("size", 36)));
            try { cursorColor = Color.parseColor(c.optString("color", "#FFFFFF")); } catch (IllegalArgumentException ignored) { cursorColor = Color.WHITE; }
            if (cursor != null) { setCursorStyle(); showCursor(); }
        } else if (type.equals("hide")) { hideCursor(); pressed = false;
        } else if (type.equals("down")) { downX = x; downY = y; downTime = System.currentTimeMillis(); pressed = true;
        } else if (type.equals("up") && pressed) {
            pressed = false;
            gesture(downX, downY, x, y, Math.max(40, Math.min(1000, System.currentTimeMillis() - downTime)));
        } else if (type.equals("scroll")) {
            float end = Math.max(1, Math.min(height - 2, y + (c.optInt("delta") > 0 ? 350 : -350)));
            gesture(x, y, x, end, 250);
        } else if (type.equals("back")) { performGlobalAction(GLOBAL_ACTION_BACK);
        } else if (type.equals("delete")) { deleteText();
        } else if (type.equals("text")) { insertText(c.optString("value")); }
    }
    private void deleteText() {
        AccessibilityNodeInfo root = getRootInActiveWindow();
        if (root == null) return;
        AccessibilityNodeInfo node = root.findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
        if (node == null || !node.isEditable() || node.getText() == null) return;
        String value = node.getText().toString();
        int start = Math.max(0, Math.min(value.length(), node.getTextSelectionStart()));
        int end = Math.max(start, Math.min(value.length(), node.getTextSelectionEnd()));
        if (start == end && start > 0) start = value.offsetByCodePoints(start, -1);
        Bundle args = new Bundle();
        args.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, value.substring(0, start) + value.substring(end));
        if (node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)) {
            Bundle selection = new Bundle();
            selection.putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_START_INT, start);
            selection.putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_END_INT, start);
            node.performAction(AccessibilityNodeInfo.ACTION_SET_SELECTION, selection);
        }
    }
    private void insertText(String text) {
        AccessibilityNodeInfo root = getRootInActiveWindow();
        if (root == null) return;
        AccessibilityNodeInfo node = root.findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
        if (node == null || !node.isEditable()) return;
        CharSequence old = node.getText();
        String value = old == null ? "" : old.toString();
        int start = Math.max(0, Math.min(value.length(), node.getTextSelectionStart()));
        int end = Math.max(start, Math.min(value.length(), node.getTextSelectionEnd()));
        Bundle args = new Bundle();
        args.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, value.substring(0, start) + text + value.substring(end));
        if (node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)) {
            Bundle selection = new Bundle();
            selection.putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_START_INT, start + text.length());
            selection.putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_END_INT, start + text.length());
            node.performAction(AccessibilityNodeInfo.ACTION_SET_SELECTION, selection);
        }
    }
    private void gesture(float x1, float y1, float x2, float y2, long duration) {
        Path path = new Path(); path.moveTo(x1, y1); path.lineTo(x2, y2);
        dispatchGesture(new GestureDescription.Builder().addStroke(new GestureDescription.StrokeDescription(path, 0, duration)).build(), null, null);
    }
    private void showCursor() {
        if (cursor == null) {
            cursor = new View(this);
            params = new WindowManager.LayoutParams(cursorSize, cursorSize, WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS, PixelFormat.TRANSLUCENT);
            params.gravity = Gravity.TOP | Gravity.LEFT;
            setCursorStyle();
            wm.addView(cursor, params);
        } else {
            params.x = (int)x - cursorSize / 2; params.y = (int)y - cursorSize / 2;
            wm.updateViewLayout(cursor, params);
        }
    }
    private void setCursorStyle() {
        GradientDrawable shape = new GradientDrawable(); shape.setShape(GradientDrawable.OVAL);
        shape.setColor(cursorColor); shape.setStroke(Math.max(2, cursorSize / 12), Color.BLACK);
        cursor.setBackground(shape);
        params.width = cursorSize; params.height = cursorSize;
        params.x = (int)x - cursorSize / 2; params.y = (int)y - cursorSize / 2;
    }
    private void hideCursor() { if (cursor != null) { wm.removeView(cursor); cursor = null; } }
    @Override public void onAccessibilityEvent(AccessibilityEvent event) { }
    @Override public void onInterrupt() { }
    @Override public void onDestroy() {
        running = false;
        try { if (server != null) server.close(); } catch (IOException ignored) { }
        hideCursor(); super.onDestroy();
    }
}
