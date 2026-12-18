package com.tufajd.holdersfera

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** Мастер первого запуска: заполнение `Settings/.env` до старта встроенного сервера. */
@Composable
fun SetupWizard(
    root: String,
    initial: Map<String, String>,
    notice: String? = null,
    onDone: (Map<String, String>) -> Unit,
) {
    val p = Pal()
    val values = remember {
        mutableStateMapOf<String, String>().apply {
            EnvSetup.FIELDS.forEach { field -> put(field.key, initial[field.key] ?: "") }
        }
    }
    var attempted by remember { mutableStateOf(false) }
    val errors = EnvSetup.errors(values)
    val scroll = rememberScrollState()

    Column(
        Modifier.fillMaxSize().background(p.bg)
            .statusBarsPadding().navigationBarsPadding().imePadding(),
    ) {
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 16.dp).padding(top = 10.dp, bottom = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Image(
                painter = painterResource(R.drawable.logo), contentDescription = null,
                modifier = Modifier.size(38.dp).clip(RoundedCornerShape(10.dp)),
            )
            Spacer(Modifier.width(10.dp))
            Column {
                Text("Holder Sfera", style = TextStyle(fontSize = 19.sp, fontWeight = FontWeight.SemiBold, color = p.text))
                SmallText("Первый запуск — настройка подключения")
            }
        }

        Column(
            Modifier.weight(1f).fillMaxWidth().verticalScroll(scroll)
                .padding(horizontal = 16.dp).padding(top = 4.dp, bottom = 18.dp),
        ) {
            SmallText(
                "Обязательные поля отмечены звёздочкой. Остальные можно пропустить — значения по умолчанию подставятся сами. Всё введённое сохраняется в файл Settings/.env в корне данных, его можно править позже (после правки перезапустите приложение).",
            )
            Spacer(Modifier.height(8.dp))
            Box(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(p.raise)
                    .border(1.dp, p.line.copy(alpha = 0.8f), RoundedCornerShape(12.dp))
                    .padding(horizontal = 12.dp, vertical = 9.dp),
            ) {
                Text(
                    "$root/Settings/.env", color = p.muted, fontSize = 12.sp,
                    fontFamily = FontFamily.Monospace,
                )
            }
            if (!notice.isNullOrBlank()) {
                Spacer(Modifier.height(8.dp))
                NoticeBox(notice, "warn")
            }
            if (attempted && errors.isNotEmpty()) {
                Spacer(Modifier.height(8.dp))
                NoticeBox(
                    "Запуск остановлен: ${errors.size} ${pluralFields(errors.size)} с ошибкой. Поля с красной рамкой нужно исправить.",
                    "error",
                )
            }
            var section = ""
            for (field in EnvSetup.FIELDS) {
                if (field.section != section) {
                    section = field.section
                    Spacer(Modifier.height(16.dp))
                    Text(
                        section,
                        style = TextStyle(fontSize = 16.sp, fontWeight = FontWeight.SemiBold, color = p.text),
                    )
                    Spacer(Modifier.height(8.dp))
                }
                val message = errors[field.key]
                val showError = message != null && (attempted || values[field.key].orEmpty().isNotBlank())
                val note = buildString {
                    append(field.hint)
                    if (field.auto) {
                        if (isNotEmpty()) append(" ")
                        append("На Android APK задаёт это поле сам, значение из .env не применяется.")
                    }
                }
                AppField(
                    value = values[field.key].orEmpty(),
                    onChange = { raw -> values[field.key] = raw.replace("\n", "").replace("\r", "") },
                    modifier = Modifier.fillMaxWidth().padding(bottom = 4.dp),
                    label = if (field.required) "${field.label} *" else field.label,
                    placeholder = field.placeholder,
                    password = field.secret,
                    mono = field.secret || field.key == "TG_API_HASH",
                    isError = showError,
                    keyboardType = if (field.numeric) KeyboardType.Number else KeyboardType.Text,
                )
                Text(
                    if (showError) message.orEmpty() else note,
                    modifier = Modifier.padding(bottom = 10.dp),
                    style = TextStyle(
                        fontSize = 11.5.sp, lineHeight = 15.sp,
                        color = if (showError) p.err else p.muted,
                    ),
                )
            }
        }

        Column(
            Modifier.fillMaxWidth().background(p.panel)
                .border(1.dp, p.line.copy(alpha = 0.5f))
                .padding(horizontal = 16.dp, vertical = 10.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            if (attempted && errors.isNotEmpty()) {
                SmallText("Исправьте отмеченные поля — без них панель не запустится.", color = p.err)
            }
            AppButton(
                "Сохранить и запустить",
                onClick = {
                    if (errors.isEmpty()) {
                        onDone(values.toMap())
                    } else {
                        attempted = true
                    }
                },
                modifier = Modifier.fillMaxWidth(),
            )
        }
    }
}

private fun pluralFields(count: Int): String {
    val rem10 = count % 10
    val rem100 = count % 100
    return if (rem10 == 1 && rem100 != 11) "поле" else if (rem10 in 2..4 && rem100 !in 12..14) "поля" else "полей"
}
