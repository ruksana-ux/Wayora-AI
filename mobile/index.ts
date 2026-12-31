import { registerRootComponent } from 'expo';

// Define the background push notification task and foreground handler at
// module scope before the app component is imported (required by expo-task-manager).
import './src/services/pushNotifications';

import App from './App';

// registerRootComponent calls AppRegistry.registerComponent('main', () => App);
// It also ensures that whether you load the app in Expo Go or in a native build,
// the environment is set up appropriately
registerRootComponent(App);
