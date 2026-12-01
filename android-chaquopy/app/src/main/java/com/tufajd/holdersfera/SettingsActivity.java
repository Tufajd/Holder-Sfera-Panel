package com.tufajd.holdersfera;

import android.app.AlarmManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.DocumentsContract;
import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.view.View;
import android.view.ViewGroup;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import androidx.appcompat.app.AppCompatActivity;
import androidx.core.widget.NestedScrollView;

import com.google.android.material.appbar.MaterialToolbar;
import com.google.android.material.button.MaterialButton;
import com.google.android.material.card.MaterialCardView;
import com.google.android.material.radiobutton.MaterialRadioButton;
import com.google.android.material.textfield.TextInputEditText;
import com.google.android.material.textfield.TextInputLayout;

import java.io.File;

public class SettingsActivity extends AppCompatActivity {
    private static final String PREFS = "holder";
    private static final int DEFAULT_PORT = 4433;
    private static final String DEFAULT_DATA = "/sdcard/holder";

    private MaterialRadioButton modeEmbedded;
    private MaterialRadioButton modeExternal;
    private TextInputLayout portLayout;
    private TextInputEditText portInput;
    private TextInputLayout urlLayout;
    private TextInputEditText urlInput;
    private TextInputLayout dirLayout;
    private TextInputEditText dirInput;
    private TextView exportsPreview;
    private MaterialButton makeDirsButton;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        SharedPreferences prefs = getSharedPreferences(PREFS, MODE_PRIVATE);
        boolean external = "external".equals(prefs.getString("mode", "embedded"));
        int port = prefs.getInt("port", DEFAULT_PORT);
        String url = prefs.getString("url", "");
        String dir = prefs.getString("data_root", DEFAULT_DATA);

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);

        MaterialToolbar toolbar = new MaterialToolbar(this);
        toolbar.setTitle("Настройки приложения");
        root.addView(toolbar, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        NestedScrollView scroll = new NestedScrollView(this);
        scroll.setFillViewport(true);
        LinearLayout content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setPadding(dp(16), dp(12), dp(16), dp(24));
        scroll.addView(content, new ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        root.addView(scroll, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));

        TextView intro = new TextView(this);
        intro.setText("Как приложение подключается к панели и где хранит данные.");
        intro.setTextSize(14f);
        intro.setAlpha(0.7f);
        intro.setPadding(dp(4), 0, dp(4), dp(12));
        content.addView(intro);

        content.addView(sectionCard("Подключение",
                buildConnectionSection(port, url, external)));

        content.addView(sectionCard("Хранилище проекта",
                buildStorageSection(dir, external)));

        LinearLayout actions = new LinearLayout(this);
        actions.setOrientation(LinearLayout.HORIZONTAL);
        actions.setPadding(0, dp(8), 0, 0);

        MaterialButton cancel = new MaterialButton(this, null,
                com.google.android.material.R.attr.materialButtonOutlinedStyle);
        cancel.setText("Отмена");
        cancel.setOnClickListener(v -> finish());

        MaterialButton save = new MaterialButton(this);
        save.setText("Сохранить");
        save.setOnClickListener(v -> save());

        LinearLayout.LayoutParams cancelLp = new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        cancelLp.setMarginEnd(dp(8));
        actions.addView(cancel, cancelLp);
        actions.addView(save, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        content.addView(actions);

        TextView about = new TextView(this);
        about.setTextSize(12f);
        about.setAlpha(0.6f);
        about.setPadding(dp(4), dp(16), dp(4), 0);
        about.setText("Holder Sfera · " + versionName() + " · нативная оболочка");
        content.addView(about);

        if (external) {
            modeExternal.setChecked(true);
        } else {
            modeEmbedded.setChecked(true);
        }
        applyMode();
        updateExports();

        setContentView(root);
    }

    private View buildConnectionSection(int port, String url, boolean external) {
        LinearLayout inner = new LinearLayout(this);
        inner.setOrientation(LinearLayout.VERTICAL);

        modeEmbedded = new MaterialRadioButton(this);
        modeEmbedded.setText("Встроенный сервер (в этом приложении)");
        modeEmbedded.setId(View.generateViewId());
        modeExternal = new MaterialRadioButton(this);
        modeExternal.setText("Подключиться к существующей панели");
        modeExternal.setId(View.generateViewId());

        android.widget.RadioGroup group = new android.widget.RadioGroup(this);
        group.addView(modeEmbedded);
        group.addView(modeExternal);
        inner.addView(group);

        portLayout = input("Порт встроенного сервера", null);
        portInput = new TextInputEditText(portLayout.getContext());
        portInput.setInputType(InputType.TYPE_CLASS_NUMBER);
        portInput.setHint(String.valueOf(DEFAULT_PORT));
        portInput.setText(String.valueOf(port));
        portLayout.addView(portInput);
        inner.addView(portLayout);

        urlLayout = input("Адрес панели", "Например http://192.168.1.10:4433");
        urlInput = new TextInputEditText(urlLayout.getContext());
        urlInput.setInputType(InputType.TYPE_TEXT_VARIATION_URI);
        urlInput.setHint("http://192.168.1.10:4433");
        urlInput.setText(url);
        urlLayout.addView(urlInput);
        inner.addView(urlLayout);

        group.setOnCheckedChangeListener((g, id) -> applyMode());
        return inner;
    }

    private View buildStorageSection(String dir, boolean external) {
        LinearLayout inner = new LinearLayout(this);
        inner.setOrientation(LinearLayout.VERTICAL);

        dirLayout = input("Каталог проекта",
                "Здесь лежат database, exports, sessions, imports, logs.");
        dirInput = new TextInputEditText(dirLayout.getContext());
        dirInput.setInputType(InputType.TYPE_CLASS_TEXT);
        dirInput.setHint(DEFAULT_DATA);
        dirInput.setText(dir);
        dirLayout.addView(dirInput);
        inner.addView(dirLayout);

        dirInput.addTextChangedListener(new TextWatcher() {
            @Override
            public void beforeTextChanged(CharSequence s, int start, int count, int after) {
            }

            @Override
            public void onTextChanged(CharSequence s, int start, int before, int count) {
                updateExports();
            }

            @Override
            public void afterTextChanged(Editable s) {
            }
        });

        exportsPreview = new TextView(this);
        exportsPreview.setTextSize(13f);
        exportsPreview.setAlpha(0.75f);
        exportsPreview.setPadding(dp(4), dp(10), dp(4), dp(6));
        inner.addView(exportsPreview);

        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setPadding(0, dp(4), 0, 0);

        makeDirsButton = new MaterialButton(this, null,
                com.google.android.material.R.attr.materialButtonOutlinedStyle);
        makeDirsButton.setText("Создать каталоги");
        makeDirsButton.setOnClickListener(v -> makeDirs());

        MaterialButton openButton = new MaterialButton(this, null,
                com.google.android.material.R.attr.materialButtonOutlinedStyle);
        openButton.setText("Открыть экспорты");
        openButton.setOnClickListener(v -> openExports());

        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        lp.setMarginEnd(dp(8));
        row.addView(makeDirsButton, lp);
        row.addView(openButton, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        inner.addView(row);
        return inner;
    }

    private MaterialCardView sectionCard(String title, View body) {
        MaterialCardView card = new MaterialCardView(this);
        card.setRadius(dp(16));
        card.setCardElevation(dp(1));
        card.setUseCompatPadding(true);

        LinearLayout inner = new LinearLayout(this);
        inner.setOrientation(LinearLayout.VERTICAL);
        inner.setPadding(dp(16), dp(14), dp(16), dp(16));

        TextView header = new TextView(this);
        header.setText(title);
        header.setTextSize(13f);
        header.setAlpha(0.65f);
        header.setPadding(dp(2), 0, 0, dp(10));
        inner.addView(header);
        inner.addView(body);
        card.addView(inner);

        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.setMargins(0, 0, 0, dp(14));
        card.setLayoutParams(lp);
        return card;
    }

    private TextInputLayout input(String hint, String helper) {
        TextInputLayout layout = new TextInputLayout(this);
        layout.setBoxBackgroundMode(TextInputLayout.BOX_BACKGROUND_OUTLINE);
        layout.setHint(hint);
        if (helper != null) {
            layout.setHelperText(helper);
        }
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.setMargins(0, dp(10), 0, 0);
        layout.setLayoutParams(lp);
        return layout;
    }

    private void applyMode() {
        boolean embedded = modeEmbedded.isChecked();
        portLayout.setEnabled(embedded);
        portInput.setEnabled(embedded);
        portLayout.setAlpha(embedded ? 1f : 0.4f);
        urlLayout.setEnabled(!embedded);
        urlInput.setEnabled(!embedded);
        urlLayout.setAlpha(embedded ? 0.4f : 1f);
        dirLayout.setEnabled(embedded);
        dirInput.setEnabled(embedded);
        dirLayout.setAlpha(embedded ? 1f : 0.5f);
        makeDirsButton.setEnabled(embedded);
    }

    private void updateExports() {
        String dir = normalizeDir();
        if (exportsPreview != null) {
            if (dir == null) {
                exportsPreview.setText("Экспорты: укажите каталог проекта");
            } else {
                exportsPreview.setText("Экспорты: " + dir + "/exports");
            }
        }
    }

    private String normalizeDir() {
        if (dirInput == null) {
            return null;
        }
        String raw = dirInput.getText().toString().trim();
        if (!raw.startsWith("/") || raw.length() < 2) {
            return null;
        }
        while (raw.length() > 1 && raw.endsWith("/")) {
            raw = raw.substring(0, raw.length() - 1);
        }
        return raw;
    }

    private void makeDirs() {
        String dir = normalizeDir();
        if (dir == null) {
            toast("Укажите абсолютный путь к каталогу");
            return;
        }
        String[] subs = {"database", "sessions", "exports", "imports", "logs", "tmp", "backups"};
        try {
            File root = new File(dir);
            if (!root.exists() && !root.mkdirs()) {
                throw new IllegalStateException("нет доступа");
            }
            for (String sub : subs) {
                new File(root, sub).mkdirs();
            }
            toast("Каталоги готовы");
            updateExports();
        } catch (Exception e) {
            toast("Не удалось создать: " + e.getMessage());
        }
    }

    private void openExports() {
        String dir = normalizeDir();
        if (dir == null) {
            toast("Укажите абсолютный путь к каталогу");
            return;
        }
        String relative = dir.startsWith("/sdcard/") ? dir.substring("/sdcard/".length()) : null;
        if (relative != null && !relative.isEmpty()) {
            String docId = "primary:" + relative + "/exports";
            Uri uri = DocumentsContract.buildDocumentUri(
                    "com.android.externalstorage.documents", docId);
            Intent view = new Intent(Intent.ACTION_VIEW);
            view.setDataAndType(uri, DocumentsContract.Document.MIME_TYPE_DIR);
            view.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
            try {
                startActivity(view);
                return;
            } catch (Exception ignored) {
            }
            Intent pick = new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE);
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                pick.putExtra("android.provider.extra.INITIAL_URI", uri);
            }
            try {
                startActivity(pick);
                return;
            } catch (Exception ignored) {
            }
        }
        toast("Экспорты: " + dir + "/exports");
    }

    private void save() {
        SharedPreferences.Editor editor = getSharedPreferences(PREFS, MODE_PRIVATE).edit();
        boolean embedded = modeEmbedded.isChecked();
        String dir = normalizeDir();

        if (embedded) {
            if (dir == null) {
                toast("Каталог проекта — абсолютный путь, например /sdcard/holder");
                return;
            }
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
            editor.putString("data_root", dir);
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
            if (dir != null) {
                editor.putString("data_root", dir);
            }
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

    private String versionName() {
        try {
            return getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
        } catch (Exception e) {
            return "1.0-beta";
        }
    }

    private void toast(String text) {
        Toast.makeText(this, text, Toast.LENGTH_SHORT).show();
    }

    private int dp(int value) {
        return Math.round(getResources().getDisplayMetrics().density * value);
    }
}
