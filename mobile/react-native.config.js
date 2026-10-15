// Leave React Native Firebase out of the native build until google-services.json exists
// (without it Firebase can't start, and the login screen falls back to Google / no account).
const fs = require('fs');
const path = require('path');

const hasFirebase = fs.existsSync(path.join(__dirname, 'google-services.json'));
const off = { platforms: { android: null, ios: null } };

module.exports = {
  dependencies: hasFirebase ? {} : { '@react-native-firebase/app': off, '@react-native-firebase/auth': off },
};
