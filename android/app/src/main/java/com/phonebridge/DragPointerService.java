package com.phonebridge;

import android.app.*;
import android.content.Intent;
import android.graphics.*;
import android.os.*;
import android.provider.Settings;
import android.view.*;
import java.net.*;
import java.io.*;

/** Visual only: never injects mouse events into an active touch gesture. */
public class DragPointerService extends Service {
    private final Handler handler = new Handler(Looper.getMainLooper());
    private volatile boolean running;
    private volatile int x, y;
    private volatile boolean visible;
    private volatile long lastUpdate;
    private ServerSocket server;
    private volatile Socket client;
    private WindowManager wm;
    private View arrow;
    private WindowManager.LayoutParams params;
    private final Runnable render = new Runnable() {
        public void run() {
            if (!running) return;
            boolean show = visible && SystemClock.uptimeMillis() - lastUpdate < 3000;
            if (show && arrow == null) {
                arrow = new View(DragPointerService.this) {
                    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
                    protected void onDraw(Canvas c) {
                        float s = getWidth() / 40f;
                        c.save(); c.scale(s, s);
                        Path p = new Path(); p.moveTo(3,3);p.lineTo(3,31);p.lineTo(11,24);
                        p.lineTo(18,39);p.lineTo(24,36);p.lineTo(17,22);p.lineTo(29,22);p.close();
                        paint.setStyle(Paint.Style.FILL);paint.setColor(Color.WHITE);c.drawPath(p,paint);
                        paint.setStyle(Paint.Style.STROKE);paint.setStrokeWidth(2);paint.setColor(Color.BLACK);c.drawPath(p,paint);c.restore();
                    }
                };
                int size = (int)(40 * getResources().getDisplayMetrics().density);
                params = new WindowManager.LayoutParams(size,size,WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                    WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
                    | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,PixelFormat.TRANSLUCENT);
                params.gravity = Gravity.TOP | Gravity.LEFT;
                params.alpha = 0.75f; // Below Android's untrusted-overlay touch opacity limit.
                params.x=x;params.y=y;
                wm.addView(arrow,params);
            } else if (show) {params.x=x;params.y=y;wm.updateViewLayout(arrow,params);}
            else if (arrow != null) {wm.removeView(arrow);arrow=null;}
            handler.postDelayed(this,16);
        }
    };
    public void onCreate() {
        super.onCreate();
        NotificationManager nm=(NotificationManager)getSystemService(NOTIFICATION_SERVICE);
        nm.createNotificationChannel(new NotificationChannel("drag-pointer","拖动指针",NotificationManager.IMPORTANCE_LOW));
        startForeground(12,new Notification.Builder(this,"drag-pointer").setContentTitle("键鼠跨屏拖动指针")
            .setSmallIcon(android.R.drawable.ic_menu_view).build());
        if (!Settings.canDrawOverlays(this)) {stopSelf();return;}
        wm=(WindowManager)getSystemService(WINDOW_SERVICE);running=true;handler.post(render);
        new Thread(() -> {
            try (ServerSocket listener=new ServerSocket(27186,1,InetAddress.getByName("127.0.0.1"))) {
                server=listener;
                while(running) {
                    try(Socket s=listener.accept()) {
                        client=s;DataInputStream in=new DataInputStream(s.getInputStream());
                        while(running) {int action=in.readUnsignedByte();int nx=in.readInt();int ny=in.readInt();x=nx;y=ny;lastUpdate=SystemClock.uptimeMillis();visible=action!=0;}
                    } catch(IOException ignored) {} finally {visible=false;client=null;}
                }
            } catch(IOException ignored) { handler.post(() -> stopSelf()); }
        },"drag-pointer").start();
    }
    public IBinder onBind(Intent i){return null;}
    public int onStartCommand(Intent i,int flags,int id){return START_NOT_STICKY;}
    public void onDestroy(){running=false;handler.removeCallbacks(render);try{if(client!=null)client.close();if(server!=null)server.close();}catch(IOException ignored){} if(arrow!=null)wm.removeView(arrow);super.onDestroy();}
}
