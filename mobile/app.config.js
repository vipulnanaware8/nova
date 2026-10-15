// Build flavors on top of app.json:
//   full (default) - sideloaded APK with every phone-link feature
//   play           - Google Play build: no SMS / call permissions, which Play only allows for
//                    default SMS/dialer apps (set NOVA_FLAVOR=play, done by the "production" EAS profile)
// Firebase login (Google, Microsoft, phone OTP, email) switches on when google-services.json
// (Firebase console → Project settings → Android app) is in this folder.
const fs = require('fs');
const path = require('path');

const GOOGLE_SERVICES = path.join(__dirname, 'google-services.json');

/** The Web OAuth client Firebase created (Google sign-in needs it to get an ID token). */
function firebaseWebClientId() {
  try {
    const gs = JSON.parse(fs.readFileSync(GOOGLE_SERVICES, 'utf8'));
    for (const client of gs.client || []) {
      const web = (client.oauth_client || []).find((c) => c.client_type === 3);
      if (web) return web.client_id;
    }
  } catch {
    // no file / not readable
  }
  return undefined;
}

module.exports = ({ config }) => {
  const flavor = process.env.NOVA_FLAVOR === 'play' ? 'play' : 'full';
  const android = { ...config.android };
  const plugins = [...(config.plugins || [])];
  const extra = { ...(config.extra || {}), flavor };

  // Package name is permanent once published - set NOVA_ANDROID_PACKAGE to your own before the first upload
  if (process.env.NOVA_ANDROID_PACKAGE) android.package = process.env.NOVA_ANDROID_PACKAGE;

  if (flavor === 'play') {
    android.blockedPermissions = [
      'android.permission.SEND_SMS',
      'android.permission.READ_SMS',
      'android.permission.CALL_PHONE',
      // Play reviews these strictly; the Play build opens the battery list and needs the overlay permission instead
      'android.permission.REQUEST_IGNORE_BATTERY_OPTIMIZATIONS',
      'android.permission.USE_FULL_SCREEN_INTENT',
    ];
  }

  if (fs.existsSync(GOOGLE_SERVICES)) {
    android.googleServicesFile = './google-services.json';
    plugins.push('@react-native-firebase/app', '@react-native-firebase/auth');
    extra.firebase = true;
    extra.firebaseWebClientId = firebaseWebClientId();
  }

  return { ...config, android, plugins, extra };
};
