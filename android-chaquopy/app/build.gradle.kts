import org.gradle.api.tasks.Sync

plugins {
    id("com.android.application")
    id("com.chaquo.python")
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
        versionCode = 4
        versionName = "1.0-beta-b4"

        ndk {
            abiFilters += listOf("arm64-v8a")
        }
    }

    buildTypes {
        debug {
            signingConfig = signingConfigs.getByName("shared")
        }
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("shared")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    sourceSets {
        getByName("main") {
            assets.srcDir(layout.buildDirectory.dir("generated/holderAssets"))
        }
    }
}

chaquopy {
    defaultConfig {
        version = "3.12"
        pip {
            install("wheels/pyaes-1.6.1-py3-none-any.whl")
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
}
