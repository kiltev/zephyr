local FIGURE_TAGS = { "Character", "Enemy", "Summon" }
local HEX_REACH = 0.6
local GAP_ABOVE_FIGURE = 0.12
local GAP_ABOVE_SURFACE = 0.18
local SURFACE_SEARCH_LIFT = 0.3
local SURFACE_SEARCH_DEPTH = 50
local RAY_CAST = 1
local SCAN_SECONDS = 0.2
local GLIDE_RATE = 9
local SETTLED_DISTANCE = 0.004
local DRIFT_SPEED = 0.001

local SPIN_SECONDS = 1.5
local SPIN_ATTACK = 0.08
local SPIN_DECAY_POWER = 3
local SPIN_DEGREES = 1080
local FULL_TURN = 2 * math.pi

local FLAT_TOP_HEXES = 2
local CARRY_DEGREES_PER_HEX = 180
local CARRY_EASE_RATE = 7
local CARRY_TOP_SPEED = 1080
local CARRY_SPEED_RESPONSE = 30
local CARRY_REST_DEGREES = 0.5
local DEGREES_PER_SPIN_INDEX = 15
local SPIN_INDEXES = 24

local BLADE_TIPS = {
  { radius = 0.86, angle = math.rad(146), width = 0.05 },
  { radius = 0.86, angle = math.rad(-37), width = 0.05 },
  { radius = 0.85, angle = math.rad(66), width = 0.04 },
}
local TRAIL_SECONDS = 0.16
local LONGEST_TRAIL = 2.4
local TRAIL_LAYERS = 3
local TRAIL_POINTS = 10

local FLAKE_COUNT = 16
local FLAKE_LIFE = 0.8
local EARLY_BURST_POWER = 1.6
local FLAKE_SIZE = 0.05
local FLAKE_SIZE_VARIATION = 0.035
local FLAKE_THICKNESS = 0.012
local FLAKE_FLIGHT = 0.3
local FLAKE_RISE = 0.45
local FLAKE_FALL = 1.1
local FLAKE_TUMBLE = 3
local GOLDEN_ANGLE = 2.4

local RING_SECONDS = 0.45
local RING_POINTS = 36
local RING_START_RADIUS = 0.35
local RING_GROWTH = 0.55
local RING_THICKNESS = 0.025
local RING_SPIKES = 12
local RING_SPIKE_DEPTH = 0.06

local WISP_COUNT = 5
local WISP_LIFE = 0.75
local WISP_POINTS = 14
local WISP_LENGTH = 1.5
local WISP_TURN = 5
local WISP_THICKNESS = 0.018
local WISP_LOWEST = -0.35
local WISP_HEIGHT_STEP = 0.12

local CALM_FOG_RATE = 8
local SPIN_FOG_RATE = 34
local FOG_BURST_SECONDS = 0.5

local WHITE = { 0.94, 1, 1 }
local ICE = { 0.55, 0.9, 1 }
local DEEP_ICE = { 0.25, 0.66, 1 }
local FROST_COLORS = { WHITE, ICE, DEEP_ICE }

local restingHeight = nil
local nextScanTime = 0
local spin = nil
local carry = nil

local function isUnder(bounds, position)
  local reachX = math.max(HEX_REACH, bounds.size.x / 2)
  local reachZ = math.max(HEX_REACH, bounds.size.z / 2)
  return math.abs(bounds.center.x - position.x) <= reachX and math.abs(bounds.center.z - position.z) <= reachZ
end

local function figureTop(figure, position)
  if figure.held_by_color then return nil end
  if not isUnder(figure.getBounds(), position) then return nil end
  local visible = figure.getVisualBoundsNormalized()
  return visible.center.y + visible.size.y / 2
end

local function highestFigureTop(position)
  local highest = nil
  for _, tag in ipairs(FIGURE_TAGS) do
    for _, figure in ipairs(getObjectsWithTag(tag)) do
      local top = figureTop(figure, position)
      if top and top > (highest or -math.huge) then highest = top end
    end
  end
  return highest
end

local function isFigure(object)
  for _, tag in ipairs(FIGURE_TAGS) do
    if object.hasTag(tag) then return true end
  end
  return false
end

local function surfaceHeight(position)
  local hits = Physics.cast({
    type = RAY_CAST,
    origin = { position.x, position.y + SURFACE_SEARCH_LIFT, position.z },
    direction = { 0, -1, 0 },
    max_distance = SURFACE_SEARCH_DEPTH,
  })
  for _, hit in ipairs(hits) do
    local object = hit.hit_object
    if object ~= self and not object.held_by_color and not isFigure(object) then return hit.point.y end
  end
  return position.y - GAP_ABOVE_SURFACE
end

local function findRestingHeight(position)
  local top = highestFigureTop(position)
  if top then return top + GAP_ABOVE_FIGURE end
  return surfaceHeight(position) + GAP_ABOVE_SURFACE
end

local function stopDrifting()
  if self.getVelocity():magnitude() > DRIFT_SPEED then self.setVelocity({ 0, 0, 0 }) end
  if self.getAngularVelocity():magnitude() > DRIFT_SPEED then self.setAngularVelocity({ 0, 0, 0 }) end
end

local function hover()
  local position = self.getPosition()
  if Time.time >= nextScanTime then
    nextScanTime = Time.time + SCAN_SECONDS
    restingHeight = findRestingHeight(position)
  end
  stopDrifting()
  local distance = restingHeight - position.y
  if math.abs(distance) < SETTLED_DISTANCE then return end
  position.y = position.y + distance * math.min(1, GLIDE_RATE * Time.delta_time)
  self.setPosition(position)
end

local function around(radius, angle, height)
  return { radius * math.cos(angle), height, radius * math.sin(angle) }
end

local function curve(pointCount, pointAt)
  local points = {}
  for step = 0, pointCount do
    points[step + 1] = pointAt(step / pointCount)
  end
  return points
end

local function addLine(lines, points, color, thickness)
  lines[#lines + 1] = { points = points, color = color, thickness = thickness, rotation = { 0, 0, 0 } }
end

local function addTrails(lines, turnRate)
  local sweep = math.min(LONGEST_TRAIL, turnRate * TRAIL_SECONDS)
  local strength = math.min(1, sweep)
  for _, tip in ipairs(BLADE_TIPS) do
    for layer = 1, TRAIL_LAYERS do
      local length = sweep * layer / TRAIL_LAYERS
      local points = curve(TRAIL_POINTS, function(fraction)
        return around(tip.radius - 0.05 * layer * fraction, tip.angle + length * fraction, 0)
      end)
      addLine(lines, points, FROST_COLORS[layer], tip.width * strength / layer)
    end
  end
end

local function addSnowflake(lines, center, size, tumble, color)
  local offsetX, offsetZ = size * math.cos(tumble), size * math.sin(tumble)
  local arms = { { offsetX, 0, offsetZ }, { -offsetZ, 0, offsetX }, { 0, size, 0 } }
  for _, arm in ipairs(arms) do
    addLine(lines, {
      { center[1] - arm[1], center[2] - arm[2], center[3] - arm[3] },
      { center[1] + arm[1], center[2] + arm[2], center[3] + arm[3] },
    }, color, FLAKE_THICKNESS)
  end
end

local function burstStart(index, count, life)
  return (index / count) ^ EARLY_BURST_POWER * (SPIN_SECONDS - life)
end

local function addFlake(lines, index, elapsed, turned)
  local age = (elapsed - burstStart(index, FLAKE_COUNT, FLAKE_LIFE)) / FLAKE_LIFE
  if age <= 0 or age >= 1 then return end
  local radius = 0.6 + 0.35 * math.sin(index) + FLAKE_FLIGHT * age
  local angle = index * GOLDEN_ANGLE - age + turned
  local height = FLAKE_RISE * age * (1 + math.cos(index)) - FLAKE_FALL * age * age * 0.5
  local size = (FLAKE_SIZE + FLAKE_SIZE_VARIATION * math.sin(index * index)) * math.sin(math.pi * age)
  addSnowflake(lines, around(radius, angle, height), size, angle + FLAKE_TUMBLE * age, FROST_COLORS[index % #FROST_COLORS + 1])
end

local function addWisp(lines, index, elapsed, turned)
  local age = (elapsed - burstStart(index, WISP_COUNT, WISP_LIFE)) / WISP_LIFE
  if age <= 0 or age >= 1 then return end
  local head = index * GOLDEN_ANGLE - WISP_TURN * age + turned
  local radius = 0.6 + 0.25 * age + 0.12 * math.cos(index)
  local height = WISP_LOWEST + WISP_HEIGHT_STEP * index
  local points = curve(WISP_POINTS, function(fraction)
    return around(radius - 0.2 * fraction, head + WISP_LENGTH * fraction, height - 0.12 * fraction)
  end)
  addLine(lines, points, FROST_COLORS[index % #FROST_COLORS + 1], WISP_THICKNESS * math.sin(math.pi * age))
end

local function addFrostRing(lines, elapsed, turned)
  local age = elapsed / RING_SECONDS
  if age >= 1 then return end
  local radius = RING_START_RADIUS + RING_GROWTH * (1 - (1 - age) ^ 2)
  local points = curve(RING_POINTS, function(fraction)
    local angle = fraction * FULL_TURN
    return around(radius + RING_SPIKE_DEPTH * math.sin(RING_SPIKES * angle), angle + turned, 0)
  end)
  addLine(lines, points, ICE, RING_THICKNESS * (1 - age))
end

local function drawFrost(elapsed, turned, turnRate)
  local lines = {}
  addTrails(lines, turnRate)
  addFrostRing(lines, elapsed, turned)
  for index = 1, FLAKE_COUNT do
    addFlake(lines, index, elapsed, turned)
  end
  for index = 1, WISP_COUNT do
    addWisp(lines, index, elapsed, turned)
  end
  self.setVectorLines(lines)
end

local function setFogRate(particlesPerSecond)
  for _, component in ipairs(self.getComponentsInChildren()) do
    if component.name == "ParticleSystem" then component.set("emissionRate", particlesPerSecond) end
  end
end

local function stopSpin()
  if not spin then return end
  self.setRotation({ 0, spin.heading, 0 })
  self.setVectorLines({})
  setFogRate(CALM_FOG_RATE)
  spin = nil
end

local function startSpin(landingHeading)
  stopSpin()
  setFogRate(SPIN_FOG_RATE)
  local heading = self.getRotation().y
  local correction = (landingHeading - heading) % 360
  spin = { startTime = Time.time, startHeading = heading, heading = landingHeading, degrees = SPIN_DEGREES + correction }
end

local function spinInPlace()
  startSpin(spin and spin.heading or self.getRotation().y)
end

local function spinSpeed(progress)
  if progress < SPIN_ATTACK then return progress / SPIN_ATTACK end
  return ((1 - progress) / (1 - SPIN_ATTACK)) ^ SPIN_DECAY_POWER
end

local function spinArea(progress)
  if progress < SPIN_ATTACK then return progress ^ 2 / (2 * SPIN_ATTACK) end
  local decayArea = (1 - SPIN_ATTACK) / (SPIN_DECAY_POWER + 1)
  local remaining = (1 - progress) / (1 - SPIN_ATTACK)
  return SPIN_ATTACK / 2 + decayArea * (1 - remaining ^ (SPIN_DECAY_POWER + 1))
end

local function calmFogAfterBurst(elapsed)
  if spin.isFogCalm or elapsed < FOG_BURST_SECONDS then return end
  spin.isFogCalm = true
  setFogRate(CALM_FOG_RATE)
end

local function animateSpin()
  local elapsed = Time.time - spin.startTime
  if elapsed >= SPIN_SECONDS then
    stopSpin()
    return
  end
  calmFogAfterBurst(elapsed)
  local progress = elapsed / SPIN_SECONDS
  local degreesPerArea = spin.degrees / spinArea(1)
  local turnedDegrees = degreesPerArea * spinArea(progress)
  local turnRate = math.rad(degreesPerArea * spinSpeed(progress) / SPIN_SECONDS)
  self.setRotation({ 0, spin.startHeading + turnedDegrees, 0 })
  drawFrost(elapsed, math.rad(turnedDegrees), turnRate)
end

local function passThroughObjects()
  self.getComponent("MeshCollider").set("isTrigger", true)
end

local function hexUnder(position)
  local across, along = position.x, position.z
  if Grid.type == FLAT_TOP_HEXES then across, along = along, across end
  local size = Grid.sizeX / 2
  local column = (across * math.sqrt(3) - along) / 3 / size
  local row = along * 2 / 3 / size
  local nearestColumn, nearestRow = math.floor(column + 0.5), math.floor(row + 0.5)
  local columnRest, rowRest = column - nearestColumn, row - nearestRow
  if math.abs(columnRest) >= math.abs(rowRest) then
    return math.floor(nearestColumn + columnRest + rowRest / 2 + 0.5) .. "," .. nearestRow
  end
  return nearestColumn .. "," .. math.floor(nearestRow + rowRest + columnRest / 2 + 0.5)
end

local function startCarry()
  carry = { hex = hexUnder(self.getPosition()), remaining = 0, speed = 0 }
end

local function heldHeading()
  return self.held_spin_index * DEGREES_PER_SPIN_INDEX
end

local function pushOnEnteringHex()
  local hex = hexUnder(self.getPosition())
  if hex == carry.hex then return end
  carry.hex = hex
  if carry.remaining > CARRY_DEGREES_PER_HEX then return end
  if carry.remaining == 0 then setFogRate(SPIN_FOG_RATE) end
  carry.remaining = carry.remaining + CARRY_DEGREES_PER_HEX
  local indexesPerHex = CARRY_DEGREES_PER_HEX / DEGREES_PER_SPIN_INDEX
  self.held_spin_index = (self.held_spin_index + indexesPerHex) % SPIN_INDEXES
end

local function settleCarried()
  carry.remaining, carry.speed = 0, 0
  self.setRotation({ 0, heldHeading(), 0 })
  self.setVectorLines({})
  setFogRate(CALM_FOG_RATE)
end

local function turnCarried()
  local wantedSpeed = math.min(CARRY_TOP_SPEED, carry.remaining * CARRY_EASE_RATE)
  carry.speed = carry.speed + (wantedSpeed - carry.speed) * math.min(1, CARRY_SPEED_RESPONSE * Time.delta_time)
  carry.remaining = math.max(0, carry.remaining - carry.speed * Time.delta_time)
  self.setRotation({ 0, heldHeading() - carry.remaining, 0 })
  local lines = {}
  addTrails(lines, math.rad(carry.speed))
  self.setVectorLines(lines)
end

local function animateCarry()
  pushOnEnteringHex()
  if carry.remaining > CARRY_REST_DEGREES then
    turnCarried()
  elseif carry.remaining > 0 or carry.speed > 0 then
    settleCarried()
  end
end

local function centerOnPointer()
  self.held_position_offset = { 0, self.held_position_offset.y, 0 }
end

local function hasLoaded()
  return not self.spawning and not self.loading_custom
end

function onUpdate()
  if self.held_by_color then
    if carry then animateCarry() end
    return
  end
  if self.getLock() or self.isSmoothMoving() then return end
  hover()
  if spin then animateSpin() end
end

function onPickUp()
  centerOnPointer()
  stopSpin()
  startCarry()
end

function onDrop()
  nextScanTime = 0
  startSpin(heldHeading())
  carry = nil
end

function onLoad()
  self.use_gravity = false
  Wait.condition(passThroughObjects, hasLoaded)
  self.addContextMenuItem("Frost spin", spinInPlace)
end
