state now = 5
state kind = "timer"
state halo = 0.32
let burn = [0, 60, 200, 24]

shader qrPillCut """
float qrPillHash(int x, int y) {
    uint h = (uint(x) * 2376512323u) ^ (uint(y) * 3625334849u);
    h ^= h >> 13;
    h *= 1540483477u;
    h ^= h >> 15;
    return float(h & 65535u) / 65535.0;
}
float qrPillNoise(float x, float y) {
    float2 cell = floor(float2(x, y));
    float2 f = float2(x, y) - cell;
    float2 s = f * f * (3.0 - 2.0 * f);
    int i = int(cell.x);
    int j = int(cell.y);
    return mix(mix(qrPillHash(i, j), qrPillHash(i + 1, j), s.x), mix(qrPillHash(i, j + 1), qrPillHash(i + 1, j + 1), s.x), s.y);
}
LOOM_LAYER_EFFECT(qrPillCut) {
    float4 burn = u.args[0];
    float since = u.time + u.args[1].y;
    float t = since < 0.86 ? since : floor(since * 20.0) / 20.0;
    float x = saturate(t / 0.36);
    float pour = burn.x + (1.0 - burn.x) * (0.55 * x + 0.45 * x * x);
    float front = (burn.z + 10.0) * min(max(burn.y - t, 0.0) / burn.y, pour);
    float settle = saturate((t - 0.36) / 0.15);
    float liquid = 1.0 - settle * settle * (3.0 - 2.0 * settle);
    float y = position.y;
    float v = (y - burn.w * 0.5) / (burn.w * 0.5);
    float ragged = 0.55 * qrPillNoise(y / 2.6 + 11.0, t * 0.7) + 0.45 * qrPillNoise(y / 0.9 + 3.0, t * 1.6);
    float meniscus = 7.0 * v * v + 0.9 * sin(y * 0.7 + t * 16.0);
    float edge = front - 4.0 * ragged * (1.0 - liquid) - meniscus * liquid;
    float cover = front >= burn.z + 10.0 ? 1.0 : (front <= 0.0 ? 0.0 : saturate((edge - position.x) * u.scale + 0.5));
    return layer.sample(position) * half(cover);
}
"""

shader qrPillDisc """
LOOM_INSTANCE(qrPillDisc) {
    float reach = instance.args.x;
    float cover = saturate((instance.args.y - length(instance.uv - 0.5) * reach) * u.scale + 0.5);
    return half4(half(cover * instance.opacity));
}
"""

shader qrPillDust """
float qrPillHash(int x, int y) {
    uint h = (uint(x) * 2376512323u) ^ (uint(y) * 3625334849u);
    h ^= h >> 13;
    h *= 1540483477u;
    h ^= h >> 15;
    return float(h & 65535u) / 65535.0;
}
float qrPillNoise(float x, float y) {
    float2 cell = floor(float2(x, y));
    float2 f = float2(x, y) - cell;
    float2 s = f * f * (3.0 - 2.0 * f);
    int i = int(cell.x);
    int j = int(cell.y);
    return mix(mix(qrPillHash(i, j), qrPillHash(i + 1, j), s.x), mix(qrPillHash(i, j + 1), qrPillHash(i + 1, j + 1), s.x), s.y);
}
float qrPillRagged(float y, float t) {
    return 0.55 * qrPillNoise(y / 2.6 + 11.0, t * 0.7) + 0.45 * qrPillNoise(y / 0.9 + 3.0, t * 1.6);
}
float qrPillMeniscus(float y, float h, float t) {
    float v = (y - h * 0.5) / (h * 0.5);
    return 7.0 * v * v + 0.9 * sin(y * 0.7 + t * 16.0);
}
float qrPillRight(float y, float w, float h) {
    float r = h * 0.5;
    return w - r + sqrt(max(r * r - (y - r) * (y - r), 0.0));
}
float qrPillFront(float4 burn, float t) {
    float x = saturate(t / 0.36);
    float pour = burn.x + (1.0 - burn.x) * (0.55 * x + 0.45 * x * x);
    return (burn.z + 10.0) * min(max(burn.y - t, 0.0) / burn.y, pour);
}
float4x4 qrPillPlace(float2 at, float radius, float alpha, float halo) {
    float side = 2.0 * radius + 2.0;
    float level = halo > 0.5 ? 1.0 : (min(floor(alpha * 5.0), 4.0) + 0.5) / 5.0;
    return float4x4(float4(at + float2(90.0, 76.0), alpha > 0.0 ? side : 0.0, 0.0), float4(side, radius, 0.0, 0.0), float4(0.0), float4(level, 0.0, 0.0, 0.0));
}
LOOM_PLACE(qrPillDust) {
    float4 burn = u.args[0];
    float halo = u.args[1].x;
    float w = burn.z;
    float h = burn.w;
    float t = u.time + u.args[1].y;
    float4x4 none = qrPillPlace(float2(0.0), 0.0, 0.0, 0.0);
    int slot = int(instance.index);
    if (slot < 18) {
        float born = 0.36 * float(slot) / 18.0;
        int seed = slot + 9000;
        float life = 0.22 + 0.2 * qrPillHash(seed, 3);
        float tau = t - born;
        if (tau < 0.0 || tau >= life) { return none; }
        float y = 2.0 + (h - 4.0) * qrPillHash(seed, 1);
        float x = min(qrPillFront(burn, born) - qrPillMeniscus(y, h, born), qrPillRight(y, w, h));
        float k = tau / life;
        float radius = (0.5 + 0.9 * qrPillHash(seed, 8)) * (1.0 - 0.5 * k);
        float2 at = float2(x + (32.0 * qrPillHash(seed, 4) - 14.0) * tau, y - (20.0 + 40.0 * qrPillHash(seed, 5)) * tau + 18.0 * tau * tau);
        return qrPillPlace(at, halo > 0.5 ? radius * 3.2 : radius, pow(1.0 - k, 1.2), halo);
    }
    if (slot < 44) {
        int seed = slot - 18 + 7000;
        float dt = t - 0.36;
        float life = 0.25 + 0.25 * qrPillHash(seed, 3);
        if (dt < 0.0 || dt >= life) { return none; }
        float k = dt / life;
        float angle = (qrPillHash(seed, 1) - 0.5) * 2.5;
        float far = (110.0 + 170.0 * qrPillHash(seed, 4)) * (1.0 - exp(-6.0 * dt)) / 6.0;
        float y = h * (0.12 + 0.76 * qrPillHash(seed, 2));
        float radius = (0.7 + 1.4 * qrPillHash(seed, 8)) * (1.0 - 0.6 * k);
        float2 at = float2(qrPillRight(y, w, h) - 2.0 + cos(angle) * far, y + sin(angle) * far - 10.0 * dt);
        return qrPillPlace(at, halo > 0.5 ? radius * 3.2 : radius, pow(1.0 - k, 1.3), halo);
    }
    if (t <= 0.36) { return none; }
    if (slot < 52) {
        float now = qrPillFront(burn, t);
        float j = float(slot - 44);
        float y = 2.0 + (h - 4.0) * j / 7.0;
        float x = now - 4.0 * qrPillRagged(y, t);
        if (halo < 0.5 || now <= 1.0 || x >= qrPillRight(y, w, h) - 0.5) { return none; }
        return qrPillPlace(float2(x, y), 1.8 + 1.2 * qrPillNoise(j * 3.1, t * 3.2), 1.0, halo);
    }
    int newest = int(floor((t - 0.36) * 90.0));
    int ring = slot - 52;
    int back = (newest - ring) % 200;
    int k = newest - (back < 0 ? back + 200 : back);
    if (k < 0) { return none; }
    float born = 0.36 + float(k) / 90.0;
    float tau = t - born;
    bool spark = qrPillHash(k, 9) > 0.92;
    float life = spark ? 0.6 + 0.5 * qrPillHash(k, 3) : 1.1 + 1.1 * qrPillHash(k, 3);
    float front = qrPillFront(burn, born);
    if (tau < 0.0 || tau >= life || front <= 1.0) { return none; }
    float y = 1.5 + (h - 3.0) * qrPillHash(k, 1);
    float x = min(front - 4.0 * qrPillRagged(y, born), qrPillRight(y, w, h)) - 0.8 + 1.4 * qrPillHash(k, 2);
    if (x <= 0.0) { return none; }
    float speed = spark ? 2.2 : 1.0;
    float part = tau / life;
    float2 at = float2(
        x + (8.0 + 24.0 * qrPillHash(k, 4)) * speed * tau + 7.0 * tau * tau + 2.2 * sin(2.6 * tau + 6.283 * qrPillHash(k, 6)) * tau,
        y - (4.0 + 14.0 * qrPillHash(k, 5)) * speed * tau - 6.0 * tau * tau + 1.8 * cos(3.3 * tau + 6.283 * qrPillHash(k, 7)) * tau);
    float radius = (spark ? 0.6 : 0.45 + 1.3 * pow(qrPillHash(k, 8), 2.2)) * (1.0 - 0.5 * part);
    float heat = max(0.0, 1.0 - part * (spark ? 1.4 : 2.5));
    if (halo > 0.5) { return heat > 0.05 ? qrPillPlace(at, radius * 3.0 * (0.6 + 0.4 * heat), 1.0, halo) : none; }
    return qrPillPlace(at, radius, min(tau * 12.0, 1.0) * pow(1.0 - part, 1.4) * 0.95, halo);
}
"""

shader qrPillShatter """
float qrPillHash(int x, int y) {
    uint h = (uint(x) * 2376512323u) ^ (uint(y) * 3625334849u);
    h ^= h >> 13;
    h *= 1540483477u;
    h ^= h >> 15;
    return float(h & 65535u) / 65535.0;
}
LOOM_PLACE(qrPillShatter) {
    float front = u.args[0].x;
    float w = u.args[0].y;
    float halo = u.args[1].x;
    float since = u.time + u.args[1].y;
    float4x4 none = float4x4(float4(0.0), float4(0.0), float4(0.0), float4(0.0));
    int seed = int(instance.index) + 5000;
    float y = 1.0 + 22.0 * qrPillHash(seed, 2);
    float bend = sqrt(max(144.0 - (y - 12.0) * (y - 12.0), 0.0));
    float left = 12.0 - bend;
    float right = min(front, w - 12.0 + bend);
    bool fine = qrPillHash(seed, 8) < 0.82;
    float life = fine ? 0.35 + 0.3 * qrPillHash(seed, 5) : 0.5 + 0.25 * qrPillHash(seed, 5);
    float heat = max(0.0, 1.0 - since / 0.2);
    if (right <= left || since >= life || (halo > 0.5 && heat <= 0.05)) { return none; }
    float x = left + (right - left) * qrPillHash(seed, 1);
    float2 away = float2((x - front * 0.5) / max(front * 0.5, 1.0), (y - 12.0) / 12.0 * 1.6);
    float angle = atan2(away.y, away.x) + (qrPillHash(seed, 3) - 0.5) * 1.6;
    float speed = (fine ? 150.0 + 300.0 * qrPillHash(seed, 4) : 80.0 + 120.0 * qrPillHash(seed, 4)) * (0.55 + 0.45 * min(length(away), 1.0));
    float drag = fine ? 6.0 : 4.5;
    float travel = speed * (1.0 - exp(-drag * since)) / drag;
    float k = since / life;
    float size = (fine ? 0.45 + 0.9 * pow(qrPillHash(seed, 9), 1.6) : 1.4 + 1.6 * qrPillHash(seed, 9)) * (1.0 - 0.45 * k);
    float radius = halo > 0.5 ? size * 3.0 : size;
    float2 at = float2(
        x + cos(angle) * travel + 2.4 * sin(5.0 * since + 6.283 * qrPillHash(seed, 6)) * since,
        y + sin(angle) * travel - (10.0 + 16.0 * qrPillHash(seed, 7)) * since * since);
    float level = halo > 0.5 ? 1.0 : (min(floor(pow(1.0 - k, 1.25) * 5.0), 4.0) + 0.5) / 5.0;
    return float4x4(float4(at + float2(90.0, 76.0), 2.0 * radius + 2.0, 0.0), float4(2.0 * radius + 2.0, radius, 0.0, 0.0), float4(0.0), float4(level, 0.0, 0.0, 0.0));
}
"""

ZStack(alignment: .topLeading) {
    Rect().fill("#3a6ea5").frame(width: 380, height: 176)
    if kind == "timer" {
        ZStack { Rect().fill("#ffffffd1").frame(width: 200, height: 24) }.frame(width: 200, height: 24).cornerRadius(12, curve: "circular").clip()
            .layerEffect("qrPillCut", burn, [0, now]).offset(x: 90, y: 76)
    }
    if kind == "timer" {
        MetalView("qrPillDisc", instances: 252, place: "qrPillDust", burn, [1, now]).frame(width: 380, height: 176).opacity(halo).blend("plusL")
        MetalView("qrPillDisc", instances: 252, place: "qrPillDust", burn, [0, now]).frame(width: 380, height: 176)
    } else {
        MetalView("qrPillDisc", instances: 185, place: "qrPillShatter", [105, 200], [1, now]).frame(width: 380, height: 176).opacity(halo).blend("plusL")
        MetalView("qrPillDisc", instances: 185, place: "qrPillShatter", [105, 200], [0, now]).frame(width: 380, height: 176)
    }
}.frame(width: 380, height: 176)
