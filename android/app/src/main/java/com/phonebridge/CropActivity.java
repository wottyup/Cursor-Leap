package com.phonebridge;

import android.app.Activity;
import android.os.Bundle;
import android.os.Environment;
import android.provider.MediaStore;
import android.content.ContentValues;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Rect;
import android.graphics.RectF;
import android.content.Intent;
import android.net.Uri;
import android.view.MotionEvent;
import android.view.View;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.Toast;
import android.util.Log;
import java.io.File;
import java.io.FileOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.Collections;

public class CropActivity extends Activity {
    private Bitmap source;
    private SelectionView selection;
    private boolean saving;
    private ServerSocket receiver;
    private final CountDownLatch selectionDone = new CountDownLatch(1);
    private volatile Rect selectedBounds;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().getDecorView().setSystemUiVisibility(
            View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_LAYOUT_STABLE);
        getWindow().setBackgroundDrawableResource(android.R.color.transparent);
        new Thread(() -> {
            int port = getIntent().getIntExtra("port", 27185);
            try (ServerSocket server = new ServerSocket(port, 1, InetAddress.getByName("127.0.0.1"))) {
                receiver = server;
                long deadline = System.currentTimeMillis() + 15000;
                while (!isFinishing() && System.currentTimeMillis() < deadline) {
                    server.setSoTimeout((int)Math.max(1, deadline - System.currentTimeMillis()));
                    try (Socket socket = server.accept(); DataInputStream in = new DataInputStream(socket.getInputStream())) {
                        socket.setSoTimeout(10000);
                        int length = in.readInt();
                        if (length < 100 || length > 40_000_000) throw new IllegalArgumentException("截图数据无效");
                        byte[] bytes = new byte[length];
                        in.readFully(bytes);
                        Bitmap bitmap = BitmapFactory.decodeByteArray(bytes, 0, bytes.length);
                        if (bitmap == null) throw new IllegalArgumentException("截图无法解码");
                        socket.getOutputStream().write(1);
                        socket.getOutputStream().flush();
                        Log.i("PhoneBridgeCrop", "received image " + bitmap.getWidth() + "x" + bitmap.getHeight());
                        runOnUiThread(() -> {
                            if (isFinishing()) { bitmap.recycle(); return; }
                            source = bitmap;
                            selection = new SelectionView();
                            ImageView image = new ImageView(this);
                            image.setImageBitmap(source);
                            image.setScaleType(ImageView.ScaleType.FIT_CENTER);
                            FrameLayout layers = new FrameLayout(this);
                            layers.addView(image, new FrameLayout.LayoutParams(-1, -1));
                            layers.addView(selection, new FrameLayout.LayoutParams(-1, -1));
                            setContentView(layers);
                        });
                        selectionDone.await(5, TimeUnit.MINUTES);
                        Rect result = selectedBounds;
                        DataOutputStream out = new DataOutputStream(socket.getOutputStream());
                        out.writeBoolean(result != null);
                        if (result != null) {
                            out.writeInt(result.left); out.writeInt(result.top);
                            out.writeInt(result.right); out.writeInt(result.bottom);
                        }
                        out.flush();
                        return;
                    } catch (java.io.EOFException emptyConnection) {
                        Log.i("PhoneBridgeCrop", "ignored empty connection");
                    }
                }
                throw new java.net.SocketTimeoutException("等待截图数据超时");
            } catch (Exception error) {
                Log.e("PhoneBridgeCrop", "receive failed", error);
                runOnUiThread(() -> { Toast.makeText(this, "无法接收截图：" + error.getMessage(), Toast.LENGTH_LONG).show(); finish(); });
            } finally { receiver = null; }
        }, "crop-receiver").start();
    }
    private void save() {
        if (saving) return;
        saving = true;
        Rect bounds = selection.cropBounds();
        if (bounds == null || bounds.width() < 10 || bounds.height() < 10) {
            saving = false;
            Toast.makeText(this, "请先拖动选择区域", Toast.LENGTH_SHORT).show(); return;
        }
        Bitmap cropped = Bitmap.createBitmap(source, bounds.left, bounds.top, bounds.width(), bounds.height());
        String name = "wotty-Cursor-Leap_" + System.currentTimeMillis() + ".png";
        Uri savedUri = null;
        try {
            if (android.os.Build.VERSION.SDK_INT >= 29) {
                ContentValues values = new ContentValues();
                values.put(MediaStore.Images.Media.DISPLAY_NAME, name);
                values.put(MediaStore.Images.Media.MIME_TYPE, "image/png");
                values.put(MediaStore.Images.Media.RELATIVE_PATH, Environment.DIRECTORY_PICTURES + "/wotty-Cursor-Leap");
                Uri uri = getContentResolver().insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values);
                if (uri == null) throw new IllegalStateException("无法创建图片");
                savedUri = uri;
                try (OutputStream out = getContentResolver().openOutputStream(uri)) {
                    if (out == null || !cropped.compress(Bitmap.CompressFormat.PNG, 100, out)) throw new IllegalStateException("保存失败");
                }
            } else {
                File dir = new File(getExternalFilesDir(Environment.DIRECTORY_PICTURES), "wotty-Cursor-Leap");
                if (!dir.exists() && !dir.mkdirs()) throw new IllegalStateException("无法创建目录");
                try (OutputStream out = new FileOutputStream(new File(dir, name))) { cropped.compress(Bitmap.CompressFormat.PNG, 100, out); }
            }
            if (savedUri != null) {
                Intent preview = new Intent(this, SharePreviewActivity.class);
                preview.setData(savedUri);
                startActivity(preview);
            }
            selectedBounds = new Rect(bounds);
            selectionDone.countDown();
            finish();
        } catch (Exception error) {
            saving = false;
            Toast.makeText(this, "保存失败：" + error.getMessage(), Toast.LENGTH_LONG).show();
        }
        finally { cropped.recycle(); }
    }
    @Override protected void onDestroy() {
        selectionDone.countDown();
        try { if (receiver != null) receiver.close(); } catch (Exception ignored) { }
        super.onDestroy();
        if (source != null) source.recycle();
    }
    @Override public void finish() {
        super.finish();
        overridePendingTransition(0, 0);
    }

    private class SelectionView extends View {
        private final Paint paint = new Paint(3);
        private final RectF imageRect = new RectF();
        private final RectF chosen = new RectF();
        private float startX, startY;
        SelectionView() { super(CropActivity.this); }
        @Override protected void onSizeChanged(int width, int height, int oldWidth, int oldHeight) {
            super.onSizeChanged(width, height, oldWidth, oldHeight);
            if (android.os.Build.VERSION.SDK_INT >= 29) {
                setSystemGestureExclusionRects(Collections.singletonList(new Rect(0, 0, width, height)));
            }
            float scale = Math.min(width / (float) source.getWidth(), height / (float) source.getHeight());
            float imageWidth = source.getWidth() * scale, imageHeight = source.getHeight() * scale;
            imageRect.set((width - imageWidth) / 2, (height - imageHeight) / 2,
                (width + imageWidth) / 2, (height + imageHeight) / 2);
        }
        @Override protected void onDraw(Canvas canvas) {
            super.onDraw(canvas);
            paint.setStyle(Paint.Style.FILL);
            paint.setColor(0x66000000);
            if (!chosen.isEmpty()) {
                canvas.drawRect(imageRect.left, imageRect.top, imageRect.right, chosen.top, paint);
                canvas.drawRect(imageRect.left, chosen.bottom, imageRect.right, imageRect.bottom, paint);
                canvas.drawRect(imageRect.left, chosen.top, chosen.left, chosen.bottom, paint);
                canvas.drawRect(chosen.right, chosen.top, imageRect.right, chosen.bottom, paint);
                paint.setColor(0xffffff00); paint.setStyle(Paint.Style.STROKE); paint.setStrokeWidth(4);
                canvas.drawRect(chosen, paint); paint.setStyle(Paint.Style.FILL);
            } else canvas.drawRect(imageRect, paint);
        }
        private float clamp(float v, float min, float max) { return Math.max(min, Math.min(max, v)); }
        @Override public boolean onTouchEvent(MotionEvent event) {
            float x = clamp(event.getX(), imageRect.left, imageRect.right);
            float y = clamp(event.getY(), imageRect.top, imageRect.bottom);
            if (event.getAction() == MotionEvent.ACTION_DOWN) { startX = x; startY = y; chosen.setEmpty(); invalidate(); return true; }
            if (event.getAction() == MotionEvent.ACTION_MOVE || event.getAction() == MotionEvent.ACTION_UP) {
                chosen.set(Math.min(startX, x), Math.min(startY, y), Math.max(startX, x), Math.max(startY, y));
                invalidate();
                if (event.getAction() == MotionEvent.ACTION_UP && chosen.width() >= 10 && chosen.height() >= 10) {
                    post(CropActivity.this::save);
                }
                return true;
            }
            return true;
        }
        Rect cropBounds() {
            if (chosen.isEmpty()) return null;
            float sx = source.getWidth() / imageRect.width(), sy = source.getHeight() / imageRect.height();
            int left = Math.max(0, (int)((chosen.left - imageRect.left) * sx));
            int top = Math.max(0, (int)((chosen.top - imageRect.top) * sy));
            int right = Math.min(source.getWidth(), (int)Math.ceil((chosen.right - imageRect.left) * sx));
            int bottom = Math.min(source.getHeight(), (int)Math.ceil((chosen.bottom - imageRect.top) * sy));
            return new Rect(left, top, right, bottom);
        }
    }
}
