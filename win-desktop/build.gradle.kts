import org.jetbrains.compose.desktop.application.dsl.TargetFormat

plugins {
    kotlin("jvm") version "2.0.21"
    kotlin("plugin.serialization") version "2.0.21"
    id("org.jetbrains.compose") version "1.7.3"
    id("org.jetbrains.kotlin.plugin.compose") version "2.0.21"
}

group = "com.tufajd.holdersfera"
version = "2.0.0"

kotlin {
    jvmToolchain(21)
}

dependencies {
    implementation("org.json:json:20240303")
    implementation("net.java.dev.jna:jna:5.14.0")
    implementation("net.java.dev.jna:jna-platform:5.14.0")
    implementation(compose.desktop.currentOs)
    implementation(compose.material3)
    implementation(compose.materialIconsExtended)
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-swing:1.9.0")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.7.3")
    implementation("sh.calvin.reorderable:reorderable:2.4.3")
}

compose.desktop {
    application {
        mainClass = "com.tufajd.holdersfera.MainKt"

        nativeDistributions {
            targetFormats(TargetFormat.Msi, TargetFormat.Exe)
            packageName = "HolderSfera"
            packageVersion = "2.0.0"
            description = "Holder Sfera — Telegram account manager"
            vendor = "Tufajd"
            modules("java.desktop", "java.net.http", "java.prefs", "java.logging", "jdk.unsupported")
            windows {
                menuGroup = "Holder Sfera"
                shortcut = true
                perUserInstall = true
                iconFile.set(project.file("src/main/resources/icon.ico"))
            }
        }
    }
}
