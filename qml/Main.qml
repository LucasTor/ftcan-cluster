import QtQuick

// Dashboard host: one swappable content layout under
// the global overlays (tell-tales, night dim, media toast). All layouts are
// built up front so switching is instant and never re-runs the intro sweeps.
// The active index lives Python-side (sensors.active_layout) so the stalk
// flash-and-hold gesture and the bench 'L' key share one code path.
Rectangle {
    id: root
    width: Theme.windowWidth
    height: Theme.windowHeight
    color: Theme.bg
    focus: true
    // DEV desktop preview: the whole cluster scaled into a half-size window
    scale: dev_scale
    transformOrigin: Item.TopLeft

    Keys.onPressed: (event) => {
        if (event.key === Qt.Key_L) {          // 'L' cycles layouts (dev / bench)
            sensors.next_layout()
            event.accepted = true
        } else if (event.key === Qt.Key_N) {   // 'N' toggles night mode (dev / bench)
            sensors.toggle_night()
            event.accepted = true
        }
    }

    // Layouts ride an infinite vertical carousel. carouselPos is a continuous
    // position that only ever advances, so every switch — including the
    // last -> 0 wrap — slides up; each slot sits at its wrapped offset in
    // (-n/2, +n/2] screen-heights from the animated position (n = layout
    // count), and the slot that jumps from one side to the other does so
    // fully off-screen.
    // Off-screen slots stop rendering entirely — the hidden map must not
    // paint. Slides only animate once live (no strip settling during boot).
    // carouselTarget is the integer destination; carouselPos animates toward
    // it. Assign absolutely, never increment carouselPos — mid-animation it
    // reads back as the fractional in-flight value, and a fast second switch
    // would bake that fraction in (layouts settling cut in half).
    property real carouselPos: 0
    property int carouselTarget: 0
    readonly property int layoutCount: sensors.layout_names.length
    property int _lastActive: 0
    Component.onCompleted: {
        carouselTarget = sensors.active_layout
        carouselPos = sensors.active_layout
        _lastActive = sensors.active_layout
        checkSlots()
    }
    // The list of layouts (decisions.LAYOUT_NAMES) and the LayoutSlots below
    // are two edits that must agree. Say so once at startup when they do
    // not, instead of drawing a wrong screen in silence: a slot without an
    // entry is never shown, an entry without a slot is an empty screen.
    function checkSlots() {
        const names = sensors.layout_names
        const seen = []
        for (let i = 0; i < root.children.length; i++) {
            const slot = root.children[i]
            if (slot.isLayoutSlot !== true)
                continue
            if (names.indexOf(slot.name) < 0)
                console.warn("Main.qml: LayoutSlot \"" + slot.name
                             + "\" is not in decisions.LAYOUT_NAMES ("
                             + names.join(", ") + "): it is never shown")
            else if (seen.indexOf(slot.name) >= 0)
                console.warn("Main.qml: more than one LayoutSlot is named \""
                             + slot.name + "\": they are drawn over each other")
            seen.push(slot.name)
        }
        for (const name of names)
            if (seen.indexOf(name) < 0)
                console.warn("Main.qml: layout \"" + name
                             + "\" of decisions.LAYOUT_NAMES has no LayoutSlot:"
                             + " it is an empty screen")
    }
    Connections {
        target: sensors
        function onLayoutChanged() {
            const a = sensors.active_layout
            const n = root.layoutCount
            root.carouselTarget += ((a - root._lastActive) % n + n) % n
            root._lastActive = a
            root.carouselPos = root.carouselTarget
        }
    }
    Behavior on carouselPos {
        enabled: sensors.live
        NumberAnimation { duration: 600; easing.type: Easing.OutCubic }
    }

    // each slot finds its place in the carousel by name (decisions.LAYOUT_NAMES)
    component LayoutSlot: Item {
        property string name
        readonly property bool isLayoutSlot: true     // for checkSlots()
        // -1: no such layout. That slot has no place in the carousel and
        // stays hidden (the wrap below would put it on the last layout's
        // position, on top of that layout).
        readonly property int index: sensors.layout_names.indexOf(name)
        width: root.width
        height: root.height
        // clip: the map projects road geometry ~160px past its slot bottom
        // (the behind-the-car near field); the Kivy build relied on the window
        // edge to cut it, here the slot boundary must do it
        clip: true
        readonly property real rel: {
            const n = root.layoutCount
            const r = (((index - root.carouselPos) % n) + n) % n
            return r > n / 2 ? r - n : r
        }
        y: rel * root.height
        visible: index >= 0 && y > -root.height && y < root.height
    }
    LayoutSlot { name: "mascot"; MascotLayout {} }
    LayoutSlot { name: "turbo"; TurboLayout {} }
    LayoutSlot { name: "street"; StreetLayout {} }
    LayoutSlot { name: "detail"; DetailLayout {} }
    LayoutSlot { name: "map"; MapLayout {} }
    LayoutSlot { name: "cockpit"; CockpitLayout {} }

    // night mode is palette-level: Theme dims informational colours in place
    // (no veil), so tell-tales and alarms stay full-brightness at night
    Binding { target: Theme; property: "night"; value: sensors.night }

    // ACC head-unit mode: the fullscreen now-playing fades over the layouts
    // when the car is off (only the clock stays on top of it)
    MediaScreen {
        opacity: sensors.acc_mode ? 1 : 0
        visible: opacity > 0.01
        Behavior on opacity { NumberAnimation { duration: 500 } }
    }

    // global overlays — declared after the layouts so they draw on top
    // (no bottom alarm banner here: the critical alarms blink in the
    // tell-tale row — lambda/egt/temp/oil have blinks=true)
    // the tell-tale row hides in ACC mode (owner's call — the media screen
    // stays clean like an OEM unit; the car is off, so nothing to warn about)
    TopAlerts {
        y: 24
        opacity: sensors.acc_mode ? 0 : 1
        visible: opacity > 0.01
        Behavior on opacity { NumberAnimation { duration: 500 } }
    }
    MediaToast {}
    // GPS wall clock (blank until the first fix) — top-right on every layout,
    // right-aligned with the map compass below it
    Text {
        x: 1612; y: 24; width: 260; height: 30
        horizontalAlignment: Text.AlignRight
        verticalAlignment: Text.AlignVCenter
        text: sensors.clock_text
        font.family: Theme.fontMono
        font.pixelSize: 26
        color: Theme.labelAccent
    }
}
