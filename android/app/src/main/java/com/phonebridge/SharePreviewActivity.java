package com.phonebridge;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.util.TypedValue;
import java.io.InputStream;

public class SharePreviewActivity extends Activity {
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable dismiss = this::finish;
    private Uri imageUri;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        imageUri = getIntent().getData();
        if (imageUri == null) { finish(); return; }
        getWindow().setBackgroundDrawableResource(android.R.color.transparent);
        getWindow().setDimAmount(0);
        getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL
            | android.view.WindowManager.LayoutParams.FLAG_WATCH_OUTSIDE_TOUCH);
        int cardWidth = dp(76);
        int imageHeight = dp(76);

        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(dp(5), dp(5), dp(5), dp(5));
        GradientDrawable background = new GradientDrawable();
        background.setColor(0xff292b31);
        background.setCornerRadius(dp(14));
        background.setStroke(dp(1), 0x55ffffff);
        card.setBackground(background);
        card.setElevation(dp(8));
        ImageView thumbnail = new ImageView(this);
        thumbnail.setScaleType(ImageView.ScaleType.CENTER_CROP);
        try (InputStream input = getContentResolver().openInputStream(imageUri)) {
            Bitmap bitmap = BitmapFactory.decodeStream(input);
            thumbnail.setImageBitmap(bitmap);
        } catch (Exception ignored) { }
        card.addView(thumbnail, new LinearLayout.LayoutParams(-1, imageHeight));
        TextView share = new TextView(this);
        share.setText("分享 ↗");
        share.setTextColor(Color.WHITE);
        share.setTextSize(13);
        share.setGravity(Gravity.CENTER);
        share.setPadding(0, dp(6), 0, dp(4));
        share.setOnClickListener(v -> share());
        card.addView(share, new LinearLayout.LayoutParams(-1, -2));
        setContentView(card);
        getWindow().setLayout(cardWidth, -2);
        android.view.WindowManager.LayoutParams params = getWindow().getAttributes();
        params.gravity = Gravity.RIGHT | Gravity.BOTTOM;
        params.x = dp(12); params.y = dp(20);
        params.width = cardWidth;
        getWindow().setAttributes(params);
        handler.postDelayed(dismiss, 10000);
    }
    private void share() {
        handler.removeCallbacks(dismiss);
        Intent intent = new Intent(Intent.ACTION_SEND);
        intent.setType("image/png");
        intent.putExtra(Intent.EXTRA_STREAM, imageUri);
        intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        startActivity(Intent.createChooser(intent, "分享截图"));
        finish();
    }
    private int dp(float value) {
        return (int)TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, value, getResources().getDisplayMetrics());
    }
    @Override public boolean onTouchEvent(android.view.MotionEvent event) {
        if (event.getAction() == android.view.MotionEvent.ACTION_OUTSIDE) finish();
        return super.onTouchEvent(event);
    }
    @Override protected void onDestroy() {
        handler.removeCallbacks(dismiss);
        super.onDestroy();
    }
}
