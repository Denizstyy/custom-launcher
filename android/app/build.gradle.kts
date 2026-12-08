import java.util.Base64
import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// Uygulamanın kendi sürümü: android/version.properties (yalnızca Android kodu değişince artırılır)
val versionProps = Properties().apply {
    rootProject.file("version.properties").inputStream().use { load(it) }
}
val appVersion: String = versionProps.getProperty("versionName")
val appVersionCode: Int = versionProps.getProperty("versionCode").toInt()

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
