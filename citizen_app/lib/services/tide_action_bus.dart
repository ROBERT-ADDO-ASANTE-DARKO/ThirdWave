// tide_action_bus.dart — cross-screen bus letting Tide (assistant_screen.dart)
// drive the app's own screens, Flutter counterpart of the government
// dashboard's frontend/src/context/TideActions.tsx. Simpler than that
// version: main.dart's _NavShell keeps every screen mounted at once via
// IndexedStack (so tab state survives switching tabs), which means a
// screen's handler is always already registered by the time an action
// arrives -- no "stash as pending, flush once the right screen mounts"
// logic needed, unlike the dashboard where pages unmount on navigation.
//
// Instantiated once in main() and threaded down through the widget tree
// like every other service here (ApiClient, ProfileController, ...) --
// not a global singleton, to match this app's existing convention.

typedef TideActionHandler = void Function(Map<String, dynamic> action);

class TideActionBus {
  final Map<String, TideActionHandler> _handlers = {};
  void Function(int tabIndex)? _navigate;

  static const Map<String, int> tabIndex = {
    'home': 0, 'my_zone': 1, 'report': 2, 'rainfall': 3, 'alert': 4, 'routing': 5, 'assistant': 6,
  };

  // Action types that imply a specific screen -- dispatch() switches to
  // that tab before handing the action to whatever's registered for it,
  // so the citizen sees it happen rather than just finding it done later.
  static const Map<String, String> _homeTab = {
    'check_zone_vulnerability': 'my_zone',
    'check_high_risk_alert': 'alert',
    'start_flood_report': 'report',
    'find_route': 'routing',
  };

  void bindNavigator(void Function(int tabIndex) navigate) => _navigate = navigate;

  /// Registers [handler] for [type]. Call the returned function (typically
  /// from the screen's dispose()) to unregister it.
  void Function() registerHandler(String type, TideActionHandler handler) {
    _handlers[type] = handler;
    return () {
      if (_handlers[type] == handler) _handlers.remove(type);
    };
  }

  void dispatch(Map<String, dynamic> action) {
    final type = action['type'] as String?;
    if (type == null) return;
    if (type == 'navigate_to_tab') {
      final index = tabIndex[action['tab']];
      if (index != null) _navigate?.call(index);
      return;
    }
    final home = _homeTab[type];
    if (home != null) _navigate?.call(tabIndex[home]!);
    _handlers[type]?.call(action);
  }
}
