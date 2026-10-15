import { registerWebModule, NativeModule } from 'expo';

import { NovaPhoneModuleEvents } from './NovaPhone.types';

// NovaPhoneModule is not available on the web platform.
class NovaPhoneModule extends NativeModule<NovaPhoneModuleEvents> {}

export default registerWebModule(NovaPhoneModule, 'NovaPhoneModule');
