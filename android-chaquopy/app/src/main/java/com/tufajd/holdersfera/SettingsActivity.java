package com.tufajd.holdersfera;

import android.app.Activity;
import android.app.AlarmManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.os.Build;
import android.os.Bundle;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.RadioButton;
import android.widget.RadioGroup;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

public class SettingsActivity extends Activity {
    private static final String PREFS = "holder";
    private static final int DEFAULT_PORT = 4433;

    private RadioGroup modes;
    private RadioButton modeEmbedded;
    private RadioButton modeExternal;
    private EditText portInput;
    private EditText urlInput;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        SharedPreferences prefs = getSharedPreferences(PREFS, MODE_PRIVATE);
        boolean external = "external".equals(prefs.getString("mode", "embedded"));
        int port = prefs.getInt("port", DEFAULT_PORT);
        String url = prefs.getString("url", "");

        ScrollView scroll = new ScrollView(this);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setBackgroundColor(Color.WHITE);
        box.setPadding(dp(24), dp(28), dp(24), dp(28));
        scroll.addView(box);

        TextView title = new TextView(this);
        title.setText("Настройки приложения");
        title.setTextSize(22f);
        title.setTextColor(Color.DKGRAY);
        box.addView(title);

        TextView hint = new TextView(this);
        hint.setText("Как приложение подключается к панели Holder Sfera.");
        hint.setTextSize(14f);
        hint.setTextColor(Color.GRAY);
        hint.setPadding(0, dp(4), 0, dp(12));
        box.addView(hint);

        modes = new RadioGroup(this);
        modeEmbedded = new RadioButton(this);
        modeEmbedded.setText("Встроенный сервер (в этом приложении)");
        modeEmbedded.setId(View.generateViewId());
        modeEmbedded.setTextColor(Color.DKGRAY);
        modeExternal = new RadioButton(this);
        modeExternal.setText("Подключиться к существующей панели");
        modeExternal.setId(View.generateViewId());
        modeExternal.setTextColor(Color.DKGRAY);
        modes.addView(modeEmbedded);
        modes.addView(modeExternal);
        box.addView(modes);

        TextView portLabel = new TextView(this);
        portLabel.setText("Порт встроенного сервера");
        portLabel.setTextColor(Color.DKGRAY);
        portLabel.setPadding(0, dp(12), 0, dp(4));
        box.addView(portLabel);

        portInput = new EditText(this);
        portInput.setInputType(InputType.TYPE_CLASS_NUMBER);
        portInput.setHint(String.valueOf(DEFAULT_PORT));
        portInput.setText(String.valueOf(port));
        portInput.setBackgroundColor(Color.parseColor("#F2F2F2"));
        box.addView(portInput);

        TextView urlLabel = new TextView(this);
        urlLabel.setText("Адрес панели");
        urlLabel.setTextColor(Color.DKGRAY);
        urlLabel.setPadding(0, dp(12), 0, dp(4));
        box.addView(urlLabel);

        urlInput = new EditText(this);
        urlInput.setInputType(InputType.TYPE_TEXT_VARIATION_URI);
        urlInput.setHint("http://192.168.1.10:4433");
        urlInput.setText(url);
        urlInput.setBackgroundColor(Color.parseColor("#F2F2F2"));
        box.addView(urlInput);

        if (external) {
            modes.check(modeExternal.getId());
        } else {
            modes.check(modeEmbedded.getId());
        }
        applyMode();

        LinearLayout buttons = new LinearLayout(this);
        buttons.setOrientation(LinearLayout.HORIZONTAL);
        buttons.setGravity(Gravity.END);
        buttons.setPadding(0, dp(20), 0, 0);

        Button cancel = new Button(this);
        cancel.setText("Отмена");
        cancel.setOnClickListener(v -> finish());

        Button save = new Button(this);
        save.setText("Сохранить");
        save.setOnClickListener(v -> save());

        buttons.addView(cancel);
        buttons.addView(save);
        box.addView(buttons);

        modes.setOnCheckedChangeListener((group, id) -> applyMode());
        setContentView(scroll);
    }

    private void applyMode() {
        boolean embedded = modes.getCheckedRadioButtonId() == modeEmbedded.getId();
        portInput.setEnabled(embedded);
        urlInput.setEnabled(!embedded);
        portInput.setAlpha(embedded ? 1f : 0.4f);
        urlInput.setAlpha(embedded ? 0.4f : 1f);
    }

    private void save() {
        SharedPreferences.Editor editor = getSharedPreferences(PREFS, MODE_PRIVATE).edit();
        if (modes.getCheckedRadioButtonId() == modeEmbedded.getId()) {
            int port;
            try {
                port = Integer.parseInt(portInput.getText().toString().trim());
            } catch (Exception e) {
                toast("Порт должен быть числом");
                return;
            }
            if (port < 1 || port > 65535) {
                toast("Порт от 1 до 65535");
                return;
            }
            editor.putString("mode", "embedded").putInt("port", port);
            editor.remove("url");
        } else {
            String url = urlInput.getText().toString().trim();
            if (url.isEmpty()) {
                toast("Укажите адрес панели");
                return;
            }
            if (!url.startsWith("http://") && !url.startsWith("https://")) {
                url = "http://" + url;
            }
            while (url.endsWith("/")) {
                url = url.substring(0, url.length() - 1);
            }
            editor.putString("mode", "external").putString("url", url);
        }
        if (!editor.commit()) {
            toast("Не удалось сохранить");
            return;
        }
        toast("Сохранено, перезапуск…");
        restart();
    }

    private void restart() {
        Intent intent = new Intent(this, MainActivity.class);
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK);
        int flags = PendingIntent.FLAG_CANCEL_CURRENT;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
            flags |= PendingIntent.FLAG_IMMUTABLE;
        }
        PendingIntent pending = PendingIntent.getActivity(this, 4501, intent, flags);
        AlarmManager alarm = (AlarmManager) getSystemService(Context.ALARM_SERVICE);
        if (alarm != null) {
            alarm.set(AlarmManager.RTC, System.currentTimeMillis() + 500, pending);
        }
        finishAffinity();
        android.os.Process.killProcess(android.os.Process.myPid());
    }

    private void toast(String text) {
        Toast.makeText(this, text, Toast.LENGTH_SHORT).show();
    }

    private int dp(int value) {
        return Math.round(getResources().getDisplayMetrics().density * value);
    }
}
