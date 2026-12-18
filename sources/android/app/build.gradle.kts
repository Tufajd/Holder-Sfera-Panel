import org.gradle.api.tasks.Sync
import java.util.Properties

plugins {
    id("com.android.application")
    id("com.chaquo.python")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("org.jetbrains.kotlin.plugin.serialization")
}

val repoRoot = rootProject.projectDir.parentFile

val localProps = Properties()
val localPropsFile = rootProject.file("local.properties")
if (localPropsFile.exists()) localPropsFile.inputStream().use { localProps.load(it) }
val pyBuildPath: String? = (project.findProperty("holder.buildPython") as String?)?.takeIf { it.isNotBlank() }
    ?: localProps.getProperty("python.dir")?.trim()?.takeIf { it.isNotEmpty() }

val holderSigningProps = Properties().apply {
    val f = File(System.getProperty("user.home"), ".holder-sfera/signing.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}

fun holderSigningProp(name: String): String =
    System.getenv(name)?.takeIf { it.isNotBlank() }
        ?: holderSigningProps.getProperty(name)
        ?: error("Нет настройки подписи $name: заполните ~/.holder-sfera/signing.properties (в репозиторий ключи не кладутся)")

val stageBackend = tasks.register<Sync>("stageBackend") {
    from(repoRoot) {
        include("main.py")
        include("core/**")
        include("web/**")
        include("database/migrations/**")
        exclude("**/__pycache__/**")
        exclude("**/*.pyc")
        exclude("web/static/fonts/**")
    }
    into(layout.buildDirectory.dir("generated/holderAssets/holder-app"))
}

tasks.matching { it.name.contains("Assets") }.configureEach {
    dependsOn(stageBackend)
}
tasks.named("preBuild") {
    dependsOn(stageBackend)
}

android {
    namespace = "com.tufajd.holdersfera"
    compileSdk = 34

    signingConfigs {
        create("shared") {
            storeFile = file(holderSigningProp("HOLDER_STORE_FILE"))
            storePassword = holderSigningProp("HOLDER_STORE_PASSWORD")
            keyAlias = holderSigningProp("HOLDER_KEY_ALIAS")
            keyPassword = holderSigningProp("HOLDER_KEY_PASSWORD")
        }
    }

    defaultConfig {
        applicationId = "com.tufajd.holdersfera"
        minSdk = 24
        targetSdk = 34
        versionCode = 15
        versionName = "1.0.0-beta.15"

        ndk {
            abiFilters += listOf("arm64-v8a")
        }
    }

    buildTypes {
        debug {
            signingConfig = signingConfigs.getByName("shared")
        }
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            signingConfig = signingConfigs.getByName("shared")
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro",
            )
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    sourceSets {
        getByName("main") {
            assets.srcDir(layout.buildDirectory.dir("generated/holderAssets"))
        }
    }
}

chaquopy {
    defaultConfig {
        version = "3.13"
        if (pyBuildPath != null) buildPython(pyBuildPath)
        pip {
            install("wheels/pyaes-1.6.1-py3-none-any.whl")
            // pydantic-core не имеет Android-колёс: FastAPI 0.115 работает с pydantic 1.x (pure Python).
            install("fastapi==0.115.12")
            install("pydantic==1.10.24")
            install("uvicorn")
            install("telethon==1.45.0")
            install("cryptography==42.0.8")
            install("python-socks[asyncio]>=2.4")
            install("jinja2>=3.1")
            install("python-multipart>=0.0.9")
            install("structlog>=24.4,<26")
            install("httpx>=0.27,<1")
        }
    }
}

dependencies {
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("com.google.android.material:material:1.12.0")

    val composeBom = platform("androidx.compose:compose-bom:2024.09.03")
    implementation(composeBom)
    implementation("androidx.activity:activity-compose:1.9.2")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-graphics")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.animation:animation")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-core")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.8.1")
    implementation("androidx.profileinstaller:profileinstaller:1.3.1")
    implementation("androidx.fragment:fragment:1.8.3")
    implementation("androidx.biometric:biometric:1.1.0")
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.7.3")
    implementation("sh.calvin.reorderable:reorderable:2.4.3")
    implementation("com.github.skydoves:cloudy:0.2.3")
}
