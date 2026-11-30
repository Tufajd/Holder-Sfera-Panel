plugins {
    id("com.android.application")
    id("com.chaquo.python")
}

android {
    namespace = "com.tufajd.holdersfera"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.tufajd.holdersfera"
        minSdk = 24
        targetSdk = 34
        versionCode = 2
        versionName = "1.0-beta-b2"

        ndk {
            abiFilters += listOf("arm64-v8a")
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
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
