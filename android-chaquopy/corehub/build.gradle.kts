import java.util.Properties

val holderSigningProps = Properties().apply {
    val f = File(System.getProperty("user.home"), ".holder-sfera/signing.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}

fun holderSigningProp(name: String): String =
    System.getenv(name)?.takeIf { it.isNotBlank() }
        ?: holderSigningProps.getProperty(name)
        ?: error("Нет настройки подписи $name: заполните ~/.holder-sfera/signing.properties (в репозиторий ключи не кладутся)")

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

android {
    namespace = "com.tufajd.holdersfera.corehub"
    compileSdk = 34
    ndkVersion = "27.0.12077973"

    signingConfigs {
        create("corehub") {
            storeFile = file(holderSigningProp("HOLDER_STORE_FILE"))
            storePassword = holderSigningProp("HOLDER_STORE_PASSWORD")
            keyAlias = holderSigningProp("HOLDER_KEY_ALIAS")
            keyPassword = holderSigningProp("HOLDER_KEY_PASSWORD")
        }
    }

    defaultConfig {
        applicationId = "com.tufajd.holdersfera.corehub"
        minSdk = 24
        targetSdk = 34
        versionCode = 1
        versionName = "1.0.0"

        ndk {
            abiFilters += listOf("armeabi-v7a", "arm64-v8a", "x86", "x86_64")
        }
    }

    buildTypes {
        debug {
            signingConfig = signingConfigs.getByName("corehub")
        }
        release {
            isMinifyEnabled = false
            isShrinkResources = false
            signingConfig = signingConfigs.getByName("corehub")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures {
        compose = true
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    packaging {
        jniLibs {
            useLegacyPackaging = false
        }
    }
}

dependencies {
    val composeBom = platform("androidx.compose:compose-bom:2024.09.03")
    implementation(composeBom)
    implementation("androidx.activity:activity-compose:1.9.2")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-graphics")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.animation:animation")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.8.1")
}
