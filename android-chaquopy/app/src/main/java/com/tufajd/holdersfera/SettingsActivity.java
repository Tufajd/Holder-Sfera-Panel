package com.tufajd.holdersfera;

import android.app.AlarmManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.drawable.Drawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.DocumentsContract;
import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import androidx.appcompat.app.AppCompatActivity;
import androidx.core.widget.NestedScrollView;

import com.google.android.material.appbar.MaterialToolbar;
import com.google.android.material.button.MaterialButton;
import com.google.android.material.button.MaterialButtonToggleGroup;
import com.google.android.material.card.MaterialCardView;
import com.google.android.material.color.MaterialColors;
import com.google.android.material.textfield.TextInputEditText;
import com.google.android.material.textfield.TextInputLayout;

import java.io.File;

public class SettingsActivity extends AppCompatActivity {
    private static final String PREFS = "holder";
    private static final int DEFAULT_PORT = 4433;
    private static final String DEFAULT_DATA = "/sdcard/holder";

    private MaterialButtonToggleGroup modeGroup;
    private MaterialButton embeddedButton;
    private MaterialButton externalButton;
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

        root.addView(buildToolbar(), new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        NestedScrollView scroll = new NestedScrollView(this);
        scroll.setFillViewport(true);
        LinearLayout content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setPadding(dp(16), dp(10), dp(16), dp(24));
        scroll.addView(content, new ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        root.addView(scroll, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));

        TextView intro = new TextView(this);
        intro.setText("Подключение к панели и каталог, в котором хранятся данные проекта.");
        intro.setTextAppearance(com.google.android.material.R.style.TextAppearance_Material3_BodySmall);
        intro.setTextColor(MaterialColors.getColor(intro,
                com.google.android.material.R.attr.colorOnSurfaceVariant, Color.GRAY));
        intro.setPadding(dp(4), 0, dp(4), dp(14));
        content.addView(intro);

        content.addView(sectionCard("Подключение",
                buildConnectionSection(port, url, external)));
        content.addView(sectionCard("Хранилище проекта",
                buildStorageSection(dir)));

        TextView about = new TextView(this);
        about.setText("Holder Sfera · " + versionName());
        about.setTextAppearance(com.google.android.material.R.style.TextAppearance_Material3_BodySmall);
        about.setTextColor(MaterialColors.getColor(about,
                com.google.android.material.R.attr.colorOnSurfaceVariant, Color.GRAY));
        about.setGravity(Gravity.CENTER);
        about.setPadding(dp(4), dp(10), dp(4), 0);
        content.addView(about);

        root.addView(buildActionBar(), new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        if (external) {
            modeGroup.check(externalButton.getId());
        } else {
            modeGroup.check(embeddedButton.getId());
        }
        applyMode();
        updateExports();

        setContentView(root);
    }

    private MaterialToolbar buildToolbar() {
        MaterialToolbar toolbar = new MaterialToolbar(this);
        toolbar.setTitle("Настройки");
        toolbar.setSubtitle("Holder Sfera");
        toolbar.setNavigationIcon(R.drawable.ic_arrow_back);
        toolbar.setNavigationContentDescription("Назад");
        toolbar.setNavigationOnClickListener(v -> finish());
        Drawable nav = toolbar.getNavigationIcon();
        if (nav != null) {
            nav.setTint(MaterialColors.getColor(toolbar,
                    com.google.android.material.R.attr.colorOnSurface, Color.BLACK));
        }
        return toolbar;
    }

    private View buildConnectionSection(int port, String url, boolean external) {
        LinearLayout inner = new LinearLayout(this);
        inner.setOrientation(LinearLayout.VERTICAL);

        modeGroup = new MaterialButtonToggleGroup(this);
        modeGroup.setSingleSelection(true);
        modeGroup.setSelectionRequired(true);

        embeddedButton = toggleButton("Встроенный");
        externalButton = toggleButton("Внешняя панель");
        inner.addView(modeGroup, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        modeGroup.addView(embeddedButton, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        modeGroup.addView(externalButton, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        modeGroup.addOnButtonCheckedListener((group, checkedId, isChecked) -> {
            if (isChecked) {
                applyMode();
            }
        });

        portLayout = field("Порт встроенного сервера",
                "Порт, на котором поднимется локальный сервер на 127.0.0.1", 0);
        portInput = new TextInputEditText(portLayout.getContext());
        portInput.setInputType(InputType.TYPE_CLASS_NUMBER);
        portInput.setText(String.valueOf(port));
        portLayout.addView(portInput);
        inner.addView(portLayout);

        urlLayout = field("Адрес панели",
                "Например http://192.168.1.10:4433", R.drawable.ic_storage);
        urlInput = new TextInputEditText(urlLayout.getContext());
        urlInput.setInputType(InputType.TYPE_TEXT_VARIATION_URI);
        urlInput.setText(url);
        urlLayout.addView(urlInput);
        inner.addView(urlLayout);

        return inner;
    }

    private View buildStorageSection(String dir) {
        LinearLayout inner = new LinearLayout(this);
        inner.setOrientation(LinearLayout.VERTICAL);

        dirLayout = field("Каталог проекта",
                "Здесь лежат database, exports, sessions, imports, logs.",
                R.drawable.ic_folder);
        dirInput = new TextInputEditText(dirLayout.getContext());
        dirInput.setInputType(InputType.TYPE_CLASS_TEXT);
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
        exportsPreview.setTextAppearance(
                com.google.android.material.R.style.TextAppearance_Material3_BodyMedium);
        exportsPreview.setTextColor(MaterialColors.getColor(exportsPreview,
                com.google.android.material.R.attr.colorOnSurface, Color.DKGRAY));
        inner.addView(buildExportsRow(exportsPreview));

        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setPadding(0, dp(10), 0, 0);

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

    private View buildExportsRow(TextView value) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(dp(4), dp(12), dp(4), dp(2));

        ImageView icon = new ImageView(this);
        icon.setImageResource(R.drawable.ic_folder);
        icon.setColorFilter(MaterialColors.getColor(icon,
                com.google.android.material.R.attr.colorOnSurfaceVariant, Color.GRAY));
        row.addView(icon, new LinearLayout.LayoutParams(dp(20), dp(20)));

        LinearLayout texts = new LinearLayout(this);
        texts.setOrientation(LinearLayout.VERTICAL);
        LinearLayout.LayoutParams tl = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        tl.setMarginStart(dp(14));
        texts.setLayoutParams(tl);

        TextView label = new TextView(this);
        label.setText("Экспорты");
        label.setTextAppearance(
                com.google.android.material.R.style.TextAppearance_Material3_LabelMedium);
        label.setTextColor(MaterialColors.getColor(label,
                com.google.android.material.R.attr.colorOnSurfaceVariant, Color.GRAY));
        texts.addView(label);
        texts.addView(value);

        row.addView(texts);
        return row;
    }

    private MaterialButton toggleButton(String text) {
        MaterialButton button = new MaterialButton(this, null,
                com.google.android.material.R.attr.materialButtonOutlinedStyle);
        button.setText(text);
        button.setCheckable(true);
        button.setSingleLine(true);
        button.setId(View.generateViewId());
        return button;
    }

    private MaterialCardView sectionCard(String title, View body) {
        MaterialCardView card = new MaterialCardView(this);
        card.setRadius(dp(20));
        card.setCardElevation(0f);
        card.setStrokeWidth(dp(1));
        card.setStrokeColor(MaterialColors.getColor(card,
                com.google.android.material.R.attr.colorOutlineVariant, Color.LTGRAY));

        LinearLayout inner = new LinearLayout(this);
        inner.setOrientation(LinearLayout.VERTICAL);
        inner.setPadding(dp(18), dp(16), dp(18), dp(18));

        TextView header = new TextView(this);
        header.setText(title);
        header.setTextAppearance(
                com.google.android.material.R.style.TextAppearance_Material3_TitleSmall);
        header.setTextColor(MaterialColors.getColor(header,
                com.google.android.material.R.attr.colorOnSurfaceVariant, Color.GRAY));
        header.setPadding(dp(2), 0, 0, dp(8));
        inner.addView(header);
        inner.addView(body);
        card.addView(inner);

        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.setMargins(0, 0, 0, dp(14));
        card.setLayoutParams(lp);
        return card;
    }

    private LinearLayout buildActionBar() {
        LinearLayout bar = new LinearLayout(this);
        bar.setOrientation(LinearLayout.HORIZONTAL);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(dp(16), dp(12), dp(16), dp(12));
        bar.setElevation(dp(8));
        bar.setBackgroundColor(MaterialColors.getColor(bar,
                com.google.android.material.R.attr.colorSurface, Color.WHITE));

        MaterialButton cancel = new MaterialButton(this, null,
                com.google.android.material.R.attr.materialButtonOutlinedStyle);
        cancel.setText("Отмена");
        cancel.setOnClickListener(v -> finish());

        MaterialButton save = new MaterialButton(this);
        save.setText("Сохранить и перезапустить");
        save.setOnClickListener(v -> save());

        LinearLayout.LayoutParams cl = new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        cl.setMarginEnd(dp(10));
        bar.addView(cancel, cl);
        bar.addView(save, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1.6f));
        return bar;
    }

    private TextInputLayout field(String hint, String helper, int startIcon) {
        TextInputLayout layout = new TextInputLayout(this);
        layout.setBoxBackgroundMode(TextInputLayout.BOX_BACKGROUND_OUTLINE);
        layout.setHint(hint);
        if (helper != null) {
            layout.setHelperText(helper);
        }
        if (startIcon != 0) {
            layout.setStartIconDrawable(startIcon);
        }
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.setMargins(0, dp(12), 0, 0);
        layout.setLayoutParams(lp);
        return layout;
    }

    private void applyMode() {
        boolean embedded = modeGroup.getCheckedButtonId() == embeddedButton.getId();
        portLayout.setVisibility(embedded ? View.VISIBLE : View.GONE);
        urlLayout.setVisibility(embedded ? View.GONE : View.VISIBLE);
        dirLayout.setEnabled(embedded);
        dirInput.setEnabled(embedded);
        dirLayout.setAlpha(embedded ? 1f : 0.5f);
        makeDirsButton.setEnabled(embedded);
    }

    private void updateExports() {
        String dir = normalizeDir();
        if (exportsPreview == null) {
            return;
        }
        if (dir == null) {
            exportsPreview.setText("укажите каталог проекта");
        } else {
            exportsPreview.setText(dir + "/exports");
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
        boolean embedded = modeGroup.getCheckedButtonId() == embeddedButton.getId();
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
