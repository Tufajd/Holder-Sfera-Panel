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
import android.view.MenuItem;
import android.view.View;
import android.view.ViewGroup;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import androidx.appcompat.app.AppCompatActivity;
import androidx.core.widget.NestedScrollView;
import androidx.transition.Fade;
import androidx.transition.TransitionManager;
import androidx.transition.TransitionSet;

import com.google.android.material.appbar.MaterialToolbar;
import com.google.android.material.bottomnavigation.BottomNavigationView;
import com.google.android.material.button.MaterialButton;
import com.google.android.material.button.MaterialButtonToggleGroup;
import com.google.android.material.card.MaterialCardView;
import com.google.android.material.color.MaterialColors;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;
import com.google.android.material.textfield.TextInputEditText;
import com.google.android.material.textfield.TextInputLayout;
import com.google.android.material.transition.MaterialSharedAxis;

import java.io.File;

public class SettingsActivity extends AppCompatActivity {
    private static final String PREFS = "holder";
    private static final int DEFAULT_PORT = 4433;
    private static final String DEFAULT_DATA = "/sdcard/holder";

    private static final int MENU_SAVE = 9001;
    private static final int TAB_CONNECTION = 1001;
    private static final int TAB_STORAGE = 1002;
    private static final int TAB_ABOUT = 1003;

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
    private TextView targetPreview;
    private MaterialButton makeDirsButton;

    private FrameLayout host;
    private View[] pages;
    private int currentIndex = -1;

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

        MaterialToolbar toolbar = buildToolbar();
        root.addView(toolbar, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        host = new FrameLayout(this);
        root.addView(host, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));

        BottomNavigationView nav = buildNav();
        root.addView(nav, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        pages = new View[]{
                buildConnectionPage(port, url),
                buildStoragePage(dir),
                buildAboutPage()
        };

        host.addView(pages[0], new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        currentIndex = 0;

        nav.setOnItemSelectedListener(item -> {
            showTab(item.getItemId());
            return true;
        });
        nav.setSelectedItemId(TAB_CONNECTION);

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

        MenuItem save = toolbar.getMenu().add(0, MENU_SAVE, 0, "Сохранить");
        save.setIcon(R.drawable.ic_check);
        save.setShowAsAction(MenuItem.SHOW_AS_ACTION_ALWAYS);
        if (save.getIcon() != null) {
            save.getIcon().setTint(MaterialColors.getColor(toolbar,
                    com.google.android.material.R.attr.colorOnSurface, Color.BLACK));
        }
        toolbar.setOnMenuItemClickListener(item -> {
            if (item.getItemId() == MENU_SAVE) {
                save();
                return true;
            }
            return false;
        });
        return toolbar;
    }

    private BottomNavigationView buildNav() {
        BottomNavigationView nav = new BottomNavigationView(this);
        nav.getMenu().add(0, TAB_CONNECTION, 0, "Подключение").setIcon(R.drawable.ic_link);
        nav.getMenu().add(0, TAB_STORAGE, 1, "Хранилище").setIcon(R.drawable.ic_folder);
        nav.getMenu().add(0, TAB_ABOUT, 2, "О приложении").setIcon(R.drawable.ic_info);
        nav.setLabelVisibilityMode(BottomNavigationView.LABEL_VISIBILITY_LABELED);
        return nav;
    }

    private void showTab(int tabId) {
        int index;
        if (tabId == TAB_STORAGE) {
            index = 1;
        } else if (tabId == TAB_ABOUT) {
            index = 2;
        } else {
            index = 0;
        }
        if (index == currentIndex) {
            return;
        }
        View incoming = pages[index];
        View outgoing = currentIndex >= 0 ? pages[currentIndex] : null;
        boolean forward = index > currentIndex;

        TransitionSet set = new TransitionSet();
        set.setOrdering(TransitionSet.ORDERING_TOGETHER);
        if (outgoing != null) {
            Fade out = new Fade(Fade.OUT);
            out.addTarget(outgoing);
            out.setDuration(120);
            set.addTransition(out);
        }
        MaterialSharedAxis in = new MaterialSharedAxis(MaterialSharedAxis.X, forward);
        in.addTarget(incoming);
        in.setDuration(220);
        set.addTransition(in);

        TransitionManager.beginDelayedTransition(host, set);
        host.removeAllViews();
        host.addView(incoming, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        currentIndex = index;
    }

    private View buildConnectionPage(int port, String url) {
        LinearLayout content = pageContent();
        content.addView(intro("Как приложение подключается к панели Holder Sfera."));

        LinearLayout body = new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL);

        modeGroup = new MaterialButtonToggleGroup(this);
        modeGroup.setSingleSelection(true);
        modeGroup.setSelectionRequired(true);
        embeddedButton = toggleButton("Встроенный");
        externalButton = toggleButton("Внешняя панель");
        modeGroup.addView(embeddedButton, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        modeGroup.addView(externalButton, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        modeGroup.addOnButtonCheckedListener((group, checkedId, isChecked) -> {
            if (isChecked) {
                applyMode();
            }
        });
        body.addView(modeGroup);

        portLayout = field("Порт встроенного сервера",
                "Локальный сервер поднимется на 127.0.0.1", 0);
        portInput = new TextInputEditText(portLayout.getContext());
        portInput.setInputType(InputType.TYPE_CLASS_NUMBER);
        portInput.setText(String.valueOf(port));
        portInput.addTextChangedListener(simpleWatcher(this::updateTarget));
        portLayout.addView(portInput);
        body.addView(portLayout);

        urlLayout = field("Адрес панели",
                "Например http://192.168.1.10:4433", R.drawable.ic_link);
        urlInput = new TextInputEditText(urlLayout.getContext());
        urlInput.setInputType(InputType.TYPE_TEXT_VARIATION_URI);
        urlInput.setText(url);
        urlInput.addTextChangedListener(simpleWatcher(this::updateTarget));
        urlLayout.addView(urlInput);
        body.addView(urlLayout);

        targetPreview = new TextView(this);
        targetPreview.setTextAppearance(
                com.google.android.material.R.style.TextAppearance_Material3_BodyMedium);
        targetPreview.setTextColor(MaterialColors.getColor(targetPreview,
                com.google.android.material.R.attr.colorOnSurface, Color.DKGRAY));
        body.addView(infoRow(R.drawable.ic_link, "Сейчас", targetPreview));

        content.addView(sectionCard("Подключение", body));
        content.addView(sectionCard("Чем это отличается",
                hint("Встроенный режим держит бэкенд и данные на телефоне. "
                        + "Внешний просто открывает панель, которая уже работает на другом устройстве.")));
        return wrap(content);
    }

    private View buildStoragePage(String dir) {
        LinearLayout content = pageContent();
        content.addView(intro("Где лежат база, сессии и экспорты проекта."));

        LinearLayout body = new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL);

        dirLayout = field("Каталог проекта",
                "database, sessions, exports, imports, logs.",
                R.drawable.ic_folder);
        dirInput = new TextInputEditText(dirLayout.getContext());
        dirInput.setInputType(InputType.TYPE_CLASS_TEXT);
        dirInput.setText(dir);
        dirInput.addTextChangedListener(simpleWatcher(this::updateExports));
        dirLayout.addView(dirInput);
        body.addView(dirLayout);

        exportsPreview = new TextView(this);
        exportsPreview.setTextAppearance(
                com.google.android.material.R.style.TextAppearance_Material3_BodyMedium);
        exportsPreview.setTextColor(MaterialColors.getColor(exportsPreview,
                com.google.android.material.R.attr.colorOnSurface, Color.DKGRAY));
        body.addView(infoRow(R.drawable.ic_folder, "Экспорты", exportsPreview));

        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setPadding(0, dp(12), 0, 0);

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
        body.addView(row);

        content.addView(sectionCard("Каталог проекта", body));
        content.addView(sectionCard("Доступ",
                hint("Для путей на /sdcard приложению нужно разрешение «Доступ ко всем файлам». "
                        + "Каталог внутри памяти приложения работает без него.")));
        return wrap(content);
    }

    private View buildAboutPage() {
        LinearLayout content = pageContent();
        content.addView(intro("Сборка и служебная информация."));

        LinearLayout info = new LinearLayout(this);
        info.setOrientation(LinearLayout.VERTICAL);
        info.addView(infoRow(R.drawable.ic_arrow_back, "Версия", valueText(versionName())));
        info.addView(infoRow(R.drawable.ic_info, "Пакет", valueText(getPackageName())));
        info.addView(infoRow(R.drawable.ic_refresh, "Оболочка", valueText("Chaquopy + Material 3")));
        content.addView(sectionCard("О приложении", info));

        LinearLayout resetBox = new LinearLayout(this);
        resetBox.setOrientation(LinearLayout.VERTICAL);
        resetBox.addView(hint("Вернуть встроенный сервер на порту 4433 и каталог по умолчанию."));
        MaterialButton reset = new MaterialButton(this, null,
                com.google.android.material.R.attr.materialButtonOutlinedStyle);
        reset.setText("Сбросить настройки");
        reset.setOnClickListener(v -> confirmReset());
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.setMargins(0, dp(12), 0, 0);
        resetBox.addView(reset, lp);
        content.addView(sectionCard("Сброс", resetBox));
        return wrap(content);
    }

    private void confirmReset() {
        new MaterialAlertDialogBuilder(this)
                .setTitle("Сбросить настройки?")
                .setMessage("Вернутся встроенный сервер на порту " + DEFAULT_PORT
                        + " и каталог " + DEFAULT_DATA + ".")
                .setNegativeButton("Отмена", null)
                .setPositiveButton("Сбросить", (dialog, which) -> {
                    getSharedPreferences(PREFS, MODE_PRIVATE).edit().clear().commit();
                    restart();
                })
                .show();
    }

    private LinearLayout pageContent() {
        LinearLayout content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setPadding(dp(16), dp(12), dp(16), dp(24));
        return content;
    }

    private View wrap(LinearLayout content) {
        NestedScrollView scroll = new NestedScrollView(this);
        scroll.setFillViewport(true);
        scroll.addView(content, new ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        return scroll;
    }

    private TextView intro(String text) {
        TextView view = new TextView(this);
        view.setText(text);
        view.setTextAppearance(
                com.google.android.material.R.style.TextAppearance_Material3_BodySmall);
        view.setTextColor(MaterialColors.getColor(view,
                com.google.android.material.R.attr.colorOnSurfaceVariant, Color.GRAY));
        view.setPadding(dp(4), 0, dp(4), dp(14));
        return view;
    }

    private TextView hint(String text) {
        TextView view = new TextView(this);
        view.setText(text);
        view.setTextAppearance(
                com.google.android.material.R.style.TextAppearance_Material3_BodySmall);
        view.setTextColor(MaterialColors.getColor(view,
                com.google.android.material.R.attr.colorOnSurfaceVariant, Color.GRAY));
        view.setPadding(dp(2), dp(4), dp(2), 0);
        return view;
    }

    private TextView valueText(String text) {
        TextView view = new TextView(this);
        view.setText(text);
        view.setTextAppearance(
                com.google.android.material.R.style.TextAppearance_Material3_BodyMedium);
        view.setTextColor(MaterialColors.getColor(view,
                com.google.android.material.R.attr.colorOnSurface, Color.DKGRAY));
        return view;
    }

    private View infoRow(int iconRes, String label, TextView value) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(dp(2), dp(10), dp(2), dp(2));

        ImageView icon = new ImageView(this);
        icon.setImageResource(iconRes);
        icon.setColorFilter(MaterialColors.getColor(icon,
                com.google.android.material.R.attr.colorOnSurfaceVariant, Color.GRAY));
        row.addView(icon, new LinearLayout.LayoutParams(dp(20), dp(20)));

        LinearLayout texts = new LinearLayout(this);
        texts.setOrientation(LinearLayout.VERTICAL);
        LinearLayout.LayoutParams tl = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        tl.setMarginStart(dp(14));
        texts.setLayoutParams(tl);

        TextView labelView = new TextView(this);
        labelView.setText(label);
        labelView.setTextAppearance(
                com.google.android.material.R.style.TextAppearance_Material3_LabelMedium);
        labelView.setTextColor(MaterialColors.getColor(labelView,
                com.google.android.material.R.attr.colorOnSurfaceVariant, Color.GRAY));
        texts.addView(labelView);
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

    private TextWatcher simpleWatcher(Runnable action) {
        return new TextWatcher() {
            @Override
            public void beforeTextChanged(CharSequence s, int start, int count, int after) {
            }

            @Override
            public void onTextChanged(CharSequence s, int start, int before, int count) {
                action.run();
            }

            @Override
            public void afterTextChanged(Editable s) {
            }
        };
    }

    private boolean isEmbedded() {
        return modeGroup.getCheckedButtonId() == embeddedButton.getId();
    }

    private void applyMode() {
        boolean embedded = isEmbedded();
        portLayout.setVisibility(embedded ? View.VISIBLE : View.GONE);
        urlLayout.setVisibility(embedded ? View.GONE : View.VISIBLE);
        dirLayout.setEnabled(embedded);
        dirInput.setEnabled(embedded);
        dirLayout.setAlpha(embedded ? 1f : 0.5f);
        makeDirsButton.setEnabled(embedded);
        updateTarget();
    }

    private void updateTarget() {
        if (targetPreview == null) {
            return;
        }
        if (isEmbedded()) {
            String p = portInput.getText().toString().trim();
            if (p.isEmpty()) {
                p = String.valueOf(DEFAULT_PORT);
            }
            targetPreview.setText("http://127.0.0.1:" + p);
        } else {
            String u = urlInput.getText().toString().trim();
            if (u.isEmpty()) {
                targetPreview.setText("адрес не задан");
            } else if (!u.startsWith("http://") && !u.startsWith("https://")) {
                targetPreview.setText("http://" + u);
            } else {
                targetPreview.setText(u);
            }
        }
    }

    private void updateExports() {
        if (exportsPreview == null) {
            return;
        }
        String dir = normalizeDir();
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
        boolean embedded = isEmbedded();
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
