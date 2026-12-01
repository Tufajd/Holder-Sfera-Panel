import org.gradle.api.tasks.Sync

plugins {
    id("com.android.application")
    id("com.chaquo.python")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

val repoRoot = rootProject.projectDir.parentFile

val stageBackend = tasks.register<Sync>("stageBackend") {
    from(repoRoot) {
        include("main.py")
        include("core/**")
        include("web/**")
        include("database/migrations/**")
        exclude("**/__pycache__/**")
        exclude("**/*.pyc")
    }
    into(layout.buildDirectory.dir("generated/holderAssets/holder-app"))
}

val stageCoreHub = tasks.register<Sync>("stageCoreHub") {
    dependsOn(":corehub:assembleRelease")
    from(project(":corehub").layout.buildDirectory.dir("outputs/apk/release")) {
        include("*.apk")
        rename { "corehub.apk" }
    }
    into(layout.buildDirectory.dir("generated/corehubAssets"))
}

tasks.matching { it.name.contains("Assets") }.configureEach {
    dependsOn(stageBackend, stageCoreHub)
}
tasks.named("preBuild") {
    dependsOn(stageBackend, stageCoreHub)
}

android {
    namespace = "com.tufajd.holdersfera"
    compileSdk = 34

    signingConfigs {
        create("shared") {
            storeFile = file("../signing/holder-debug.p12")
            storePassword = "android"
            keyAlias = "holdersfera"
            keyPassword = "android"
        }
    }

    defaultConfig {
        applicationId = "com.tufajd.holdersfera"
        minSdk = 24
        targetSdk = 34
        versionCode = 11
        versionName = "1.0-beta-b11"

        ndk {
            abiFilters += listOf("armeabi-v7a", "arm64-v8a", "x86", "x86_64")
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
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    sourceSets {
        getByName("main") {
            assets.srcDir(layout.buildDirectory.dir("generated/holderAssets"))
            assets.srcDir(layout.buildDirectory.dir("generated/corehubAssets"))
        }
    }
}

chaquopy {
    defaultConfig {
        version = "3.11"
        pip {
            install("wheels/pyaes-1.6.1-py3-none-any.whl")
            install("wheels/tgconvertor-0.3.0-py3-none-any.whl")
            install("fastapi")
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
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.8.1")
    implementation("androidx.profileinstaller:profileinstaller:1.3.1")
    implementation("androidx.fragment:fragment:1.8.3")
    implementation("androidx.biometric:biometric:1.1.0")
    implementation("androidx.core:core-ktx:1.13.1")
}
