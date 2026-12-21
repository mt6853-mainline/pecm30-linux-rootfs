local source = assert(arg[1])
local fixture

local function object(kind, properties)
  local instance = {kind = kind, properties = {}, callbacks = {}, managed = {}, writes = 0, ["bound-id"] = 100}
  for key, value in pairs(properties or {}) do instance.properties[key] = tostring(value) end
  function instance:connect(signal, callback) self.callbacks[signal] = callback end
  function instance:activate(features, callback)
    if self.kind == "api.alsa.enum.udev" then
      if fixture.initial then
        self.callbacks["create-object"](self, 5, "device", "api.alsa.device", fixture.initial)
      end
    else
      table.insert(fixture.pending, {object = self, callback = callback})
    end
  end
  function instance:deactivate(features) self.deactivated = true end
  function instance:store_managed_object(id, value)
    self.managed[id] = value
    self.stores = (self.stores or 0) + 1
  end
  function instance:get_managed_object(id) return self.managed[id] end
  function instance:set_managed_pending(id) end
  function instance:get_property(name) return self.properties[name] end
  function instance:set_param(name, value) self.writes = self.writes + 1 end
  function instance:iterate_params(name)
    local emitted = false
    return function()
      if emitted then return nil end
      emitted = true
      return {index = 1}
    end
  end
  return instance
end

local function target()
  return {["device.name"] = "platform-sound", ["api.alsa.card"] = "5",
      ["api.alsa.card.name"] = "mt6853_mt6359", ["device.recover-on-error"] = "true"}
end

local function begin(options)
  options = options or {}
  fixture = {allowed = options.allowed ~= false, pending = {}, timers = {}, reservations = {},
      initial = options.unrelated and {["device.name"] = "usb-test", ["api.alsa.card"] = "6"} or target()}
  package.loaded["common-utils"] = nil
  package.preload["common-utils"] = function()
    return {parseBool = function(value) return value == true or value == "true" end,
        get_application_name = function() return "fixture" end, parseParam = function(value) return value end}
  end
  Features = {ALL = 255}
  Feature = {SpaDevice = {ENABLED = 1}}
  Log = {open_topic = function() return setmetatable({}, {__index = function() return function() end end}) end}
  Core = {test_feature = function() return true end, get_vm_type = function() return "" end,
      timeout_add = function(delay, callback) table.insert(fixture.timers, callback) end}
  Conf = {get_section_as_properties = function() return {} end, get_section_as_json = function() return {} end}
  Json = {Array = function(value) return value end}
  JsonUtils = {match_rules_update_properties = function(rules, properties) return properties end}
  Interest = function(value) return value end
  Constraint = function(value) return value end
  ObjectManager = function()
    local manager = object("manager")
    function manager:lookup(query) return fixture.lookup end
    function manager:activate() end
    return manager
  end
  Settings = {get_boolean = function() return false end}
  GLib = {get_monotonic_time = function() return 1000000 end}
  Pod = {Object = function(value) return value end}
  SpaDevice = function(kind, properties) return object(kind, properties) end
  Node = function(kind, properties) return object("node", properties) end
  fixture.dbus = object("dbus")
  fixture.dbus.state = "connected"
  fixture.rd_plugin = {call = function(self, method, name)
    if method == "get-dbus" then return fixture.dbus end
    if method == "destroy-reservation" then
      fixture.destroyed = (fixture.destroyed or 0) + 1
      return
    end
    assert(method == "create-reservation")
    local reservation = object("reservation")
    reservation.state = options.busy and "busy" or "available"
    function reservation:call(action)
      if action == "acquire" and not options.busy then
        self.state = "acquired"
        self.callbacks["notify::state"](self)
      elseif action == "release" then
        self.state = "busy"
        self.callbacks["notify::state"](self)
      end
    end
    table.insert(fixture.reservations, reservation)
    return reservation
  end}
  fixture.gate = object("gate")
  function fixture.gate:call(method, generation, card, identity)
    if method == "media-allowed" then return fixture.allowed end
    if method == "bind-monitor" then
      assert(generation == "pecm30-alsa-0.5.19-media-gate-v1")
      fixture.native_generation = (fixture.native_generation or 0) + 1
      return fixture.native_generation
    end
    if method == "unbind-monitor" then return generation == fixture.native_generation end
    assert(method == "bind-card" or method == "unbind-card")
    assert(card == 5)
    if method == "bind-card" then assert(identity == "mt6853mt6359") end
    if options.reject_native_card then return false end
    return generation == fixture.native_generation
  end
  Plugin = {find = function(name)
    if name == "reserve-device" then return fixture.rd_plugin end
    if name == "pecm30-speech-media-gate" and not options.no_plugin then return fixture.gate end
  end}
  dofile(source)
end

local function complete(pending)
  assert(pending and pending.callback)
  pending.callback(pending.object, nil)
  return pending.object
end

local tests = {}

function tests.absent_plugin_fails_closed()
  begin({no_plugin = true})
  assert(#fixture.pending == 0)
  assert(speech_gate_cards[5] ~= nil)
end

function tests.unbound_native_card_does_not_create_devices()
  begin({reject_native_card = true})
  assert(#fixture.pending == 0)
  speech_gate_changed()
  assert(#fixture.pending == 0 and speech_gate_cards[5].native_bound == false)
end

function tests.monitor_close_unbinds_native_generation()
  begin()
  local previous = speech_gate_native_generation
  fixture.dbus.state = "closed"
  fixture.dbus.callbacks["notify::state"](fixture.dbus)
  assert(previous > 0 and speech_gate_native_generation == 0)
  assert(next(speech_gate_cards) == nil and monitor == nil)
end

function tests.blocked_then_unblocked_recreates_only_once()
  begin({allowed = false})
  assert(#fixture.pending == 0)
  fixture.allowed = true
  speech_gate_changed()
  assert(#fixture.pending == 1)
  speech_gate_changed()
  assert(#fixture.pending == 1)
  local device = complete(fixture.pending[1])
  assert(monitor.managed[5] == device)
end

function tests.crash_latch_wins_over_reacquired_reservation()
  begin()
  local device = complete(fixture.pending[1])
  fixture.allowed = false
  speech_gate_changed()
  assert(device.deactivated and monitor.managed[5] == nil)
  fixture.reservations[1].callbacks["notify::state"](fixture.reservations[1])
  speech_gate_changed()
  assert(#fixture.pending == 1)
end

function tests.stale_device_activation_cannot_replace_new_device()
  begin()
  local old = fixture.pending[1]
  fixture.allowed = false
  speech_gate_changed()
  fixture.allowed = true
  speech_gate_changed()
  local device = complete(fixture.pending[2])
  complete(old)
  assert(old.object.deactivated)
  assert(monitor.managed[5] == device)
end

function tests.node_creation_and_async_completion_recheck_latch()
  begin()
  local device = complete(fixture.pending[1])
  fixture.allowed = false
  createNode(device, 1, "node", "adapter", {})
  assert(#fixture.pending == 1)
  fixture.allowed = true
  createNode(device, 1, "node", "adapter", {["api.alsa.pcm.stream"] = "playback", ["node.nick"] = "test"})
  assert(#fixture.pending == 2)
  fixture.allowed = false
  local node = complete(fixture.pending[2])
  assert(node.deactivated and device.managed[1] == nil)
end

function tests.old_monitor_and_reservation_callbacks_are_ignored()
  begin()
  local old_monitor = monitor
  local old_reservation = fixture.reservations[1]
  complete(fixture.pending[1])
  monitor = createMonitor()
  local count = #fixture.pending
  local destroyed = fixture.destroyed
  old_reservation.callbacks["notify::state"](old_reservation)
  old_monitor.callbacks["create-object"](old_monitor, 5, "device", "api.alsa.device", target())
  old_monitor.callbacks["object-removed"](old_monitor, 5)
  assert(#fixture.pending == count and fixture.destroyed == destroyed)
  local device = complete(fixture.pending[count])
  assert(monitor.managed[5] == device)
end

function tests.unrelated_card_keeps_upstream_behavior()
  begin({no_plugin = true, unrelated = true})
  assert(#fixture.pending == 1 and next(speech_gate_cards) == nil)
  local device = complete(fixture.pending[1])
  assert(monitor.managed[5] == device)
end

function tests.clear_marker_does_not_steal_busy_reservation()
  begin({allowed = false, busy = true})
  fixture.allowed = true
  speech_gate_changed()
  assert(#fixture.pending == 0)
  fixture.reservations[1].state = "acquired"
  fixture.reservations[1].callbacks["notify::state"](fixture.reservations[1])
  assert(#fixture.pending == 1)
end

function tests.delayed_profile_restore_rechecks_latch_and_identity()
  for _, foreign in ipairs({false, true}) do
    begin()
    local device = complete(fixture.pending[1])
    local node = object("node", {["node.name"] = "fixture", ["device.id"] = "100"})
    fixture.lookup = device
    monitorNodeError(node)
    node.callbacks["state-changed"](node, "running", "error")
    assert(device.writes == 1 and #fixture.timers == 1)
    if foreign then
      fixture.lookup = object("replacement", device.properties)
    else
      fixture.allowed = false
    end
    fixture.timers[1]()
    assert(device.writes == 1)
    if foreign then assert(fixture.lookup.writes == 0) end
  end
end

function tests.removed_card_cannot_be_recreated_by_file_event()
  begin()
  local reservation = fixture.reservations[1]
  complete(fixture.pending[1])
  monitor.callbacks["object-removed"](monitor, 5)
  speech_gate_changed()
  reservation.callbacks["notify::state"](reservation)
  assert(#fixture.pending == 1 and next(speech_gate_cards) == nil)
end

local names = {}
for name in pairs(tests) do table.insert(names, name) end
table.sort(names)
print("1.." .. #names)
for index, name in ipairs(names) do
  tests[name]()
  print("ok " .. index .. " " .. name)
end
