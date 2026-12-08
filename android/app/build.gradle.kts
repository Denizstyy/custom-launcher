import java.util.Base64

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// Sürüm, masaüstü uygulamasıyla aynı: gradle ... -PappVersion=1.12.0 (CI src/launcher/__init__.py'den okur)
val appVersion = (findProperty("appVersion") as String?) ?: "0.0.1"
val parts = appVersion.split(".").map { it.filter(Char::isDigit).ifEmpty { "0" }.toInt() } + listOf(0, 0, 0)
val appVersionCode = parts[0] * 10000 + parts[1] * 100 + parts[2]

// İmzalama: ANDROID_KEYSTORE_B64 + ANDROID_KEYSTORE_PASSWORD tanımlıysa kalıcı anahtar; yoksa hata ayıklama anahtarı
val keystoreB64: String? = System.getenv("ANDROID_KEYSTORE_B64")?.takeIf { it.isNotBlank() }
val keystorePassword: String? = System.getenv("ANDROID_KEYSTORE_PASSWORD")?.takeIf { it.isNotBlank() }

android {
    namespace = "io.github.denizstyy.customlauncher.remote"
    compileSdk = 35

    defaultConfig {
        applicationId = "io.github.denizstyy.customlauncher.remote"
        minSdk = 24
        targetSdk = 35
        versionCode = appVersionCode
        versionName = appVersion
    }

    signingConfigs {
        if (keystoreB64 != null && keystorePassword != null) {
            create("release") {
                val file = layout.buildDirectory.file("release.keystore").get().asFile
                file.parentFile.mkdirs()
                file.writeBytes(Base64.getDecoder().decode(keystoreB64.trim()))
                storeFile = file
                storePassword = keystorePassword
                keyAlias = System.getenv("ANDROID_KEY_ALIAS")?.takeIf { it.isNotBlank() } ?: "customlauncher"
                keyPassword = keystorePassword
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.findByName("release") ?: signingConfigs.getByName("debug")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("com.journeyapps:zxing-android-embedded:4.3.0")   // QR okuyucu (kamera)
}
