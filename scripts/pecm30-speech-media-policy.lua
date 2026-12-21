speech_gate_plugin = Plugin.find("pecm30-speech-media-gate")
speech_gate_generation = 0
speech_gate_parent = nil
speech_gate_cards = {}
speech_gate_native_generation = 0

function speech_gate_target(properties)
  return properties["pecm30.speech-media-gate"] == "true" or
      properties["api.alsa.card.id"] == "mt6853mt6359" or
      properties["api.alsa.card.name"] == "mt6853_mt6359" or
      properties["alsa.card_name"] == "mt6853_mt6359" or
      properties["device.name"] == "alsa_card.platform-sound" or
      properties["device.name"] == "platform-sound"
end

function speech_gate_current(entry)
  return entry ~= nil and speech_gate_cards[entry.id] == entry and
      entry.parent == speech_gate_parent and entry.generation == speech_gate_generation
end

function speech_gate_allowed(entry)
  return speech_gate_current(entry) and speech_gate_plugin ~= nil and
      entry.native_bound == true and
      entry.rd ~= nil and entry.rd["state"] == "acquired" and
      speech_gate_plugin:call("media-allowed") == true
end

function speech_gate_entry(properties)
  local entry = speech_gate_cards[tonumber(properties["spa.object.id"])]
  if speech_gate_current(entry) and
      tonumber(properties["pecm30.speech-generation"]) == entry.generation then
    return entry
  end
  return nil
end

function speech_gate_device_allowed(properties, device)
  if not speech_gate_target(properties) then
    return true
  end
  local entry = speech_gate_entry(properties)
  return speech_gate_allowed(entry) and
      tonumber(properties["pecm30.speech-attempt"]) == entry.attempt and
      (device == nil or entry.device == device)
end

function speech_gate_drop(entry)
  local device = entry.device
  entry.device = nil
  entry.pending = false
  entry.attempt = entry.attempt + 1
  if device then
    device:deactivate(Features.ALL)
  end
  removeDevice(entry.parent, entry.id)
  entry.parent:store_managed_object(entry.id, nil)
end

function speech_gate_reset(parent)
  local previous = speech_gate_cards
  speech_gate_cards = {}
  speech_gate_generation = speech_gate_generation + 1
  speech_gate_parent = parent
  if speech_gate_plugin then
    if parent then
      speech_gate_native_generation = speech_gate_plugin:call("bind-monitor", "pecm30-alsa-0.5.19-media-gate-v1")
    else
      speech_gate_plugin:call("unbind-monitor", speech_gate_native_generation)
      speech_gate_native_generation = 0
    end
  end
  for _, entry in pairs(previous) do
    speech_gate_drop(entry)
    if entry.rd and rd_plugin then
      rd_plugin:call("destroy-reservation", entry.properties["api.dbus.ReserveDevice1"])
    end
  end
end

function speech_gate_prepare(parent, id, factory, properties)
  if not speech_gate_target(properties) then
    return nil
  end
  properties["pecm30.speech-media-gate"] = "true"
  properties["pecm30.speech-generation"] = tostring(speech_gate_generation)
  properties["spa.object.id"] = id
  properties["api.alsa.split-enable"] = false
  local entry = {parent = parent, id = id, factory = factory, properties = properties,
      generation = speech_gate_generation, attempt = 0, pending = false,
      native_generation = speech_gate_native_generation, native_bound = false}
  speech_gate_cards[id] = entry
  local card = tonumber(properties["api.alsa.card"])
  if speech_gate_plugin and speech_gate_native_generation ~= 0 and card and
      card >= 0 and card <= 255 and card == math.floor(card) then
    entry.native_bound = speech_gate_plugin:call("bind-card", speech_gate_native_generation,
        card, "mt6853mt6359") == true
    entry.card = card
  end
  return entry
end

function speech_gate_begin(properties)
  if not speech_gate_target(properties) then
    return true, properties, nil
  end
  local entry = speech_gate_entry(properties)
  if not speech_gate_allowed(entry) or entry.pending or entry.device then
    return false
  end
  entry.attempt = entry.attempt + 1
  entry.pending = true
  local copy = {}
  for key, value in pairs(properties) do
    copy[key] = value
  end
  copy["pecm30.speech-attempt"] = tostring(entry.attempt)
  return true, copy, entry
end

function speech_gate_device_complete(entry, device, error)
  if entry == nil then
    return true
  end
  if error or not speech_gate_device_allowed(device.properties, device) then
    if entry.device == device then
      speech_gate_drop(entry)
    else
      device:deactivate(Features.ALL)
    end
    return false
  end
  entry.pending = false
  return true
end

function speech_gate_node_complete(parent, id, node)
  if speech_gate_device_allowed(parent.properties, parent) then
    return true
  end
  node:deactivate(Features.ALL)
  local entry = speech_gate_entry(parent.properties)
  if entry and entry.device == parent then
    removeNode(parent, id)
  end
  return false
end

function speech_gate_remove(parent, id)
  local entry = speech_gate_cards[id]
  if entry and entry.parent == parent then
    speech_gate_cards[id] = nil
    if speech_gate_plugin and entry.native_bound then
      speech_gate_plugin:call("unbind-card", entry.native_generation, entry.card)
    end
    speech_gate_drop(entry)
    if entry.rd and rd_plugin then
      rd_plugin:call("destroy-reservation", entry.properties["api.dbus.ReserveDevice1"])
    end
    device_names_table[entry.properties["device.name"]] = nil
    device_recovery_table[entry.properties["device.name"]] = nil
    return true
  end
  return false
end

function speech_gate_changed()
  for _, entry in pairs(speech_gate_cards) do
    if not speech_gate_allowed(entry) then
      speech_gate_drop(entry)
    elseif not entry.pending and not entry.device then
      createDevice(entry.parent, entry.id, entry.factory, entry.properties)
    end
  end
end

if speech_gate_plugin then
  speech_gate_plugin:connect("changed", speech_gate_changed)
end
