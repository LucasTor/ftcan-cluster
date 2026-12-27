import QtQuick
import QtQuick.Shapes
import Cluster 1.0

// Perspective map + HUD: the ground, the road ribbons and the street tags
// come from the Python MapItem; distance fog, the nav-style car marker and the
// HUD (speed, the road being driven, the next cross street, compass) live
// here.
Item {
    anchors.fill: parent

    MapItem {
        id: map
        anchors.fill: parent
        source: sensors
        dim: Theme.dim
        // the street / place tags: a pool the item fills and moves itself
        Repeater {
            model: 17     // map_geometry.LABEL_POOL
            MapLabel {}
        }
    }
    // the pose is advanced once per display frame (dead reckoning between
    // GPS fixes); a frame in which nothing moved repaints nothing
    FrameAnimation {
        running: map.visible
        onTriggered: map.frame()
    }

    // distance fog: transparent -> solid BG rising to the horizon band, with
    // a faint band of city glow where the ground meets it
    Rectangle {
        x: 0; y: 185; width: parent.width; height: 135
        gradient: Gradient {
            GradientStop { position: 0.0; color: "black" }
            GradientStop { position: 1.0; color: "transparent" }
        }
    }
    Rectangle {
        x: 0; y: 0; width: parent.width; height: 185
        color: "black"
    }
    Rectangle {
        x: 0; y: 150; width: parent.width; height: 110
        opacity: 1 - Theme.dim * 0.55
        gradient: Gradient {
            GradientStop { position: 0.0; color: "transparent" }
            GradientStop { position: 0.45; color: Qt.rgba(0.353, 0.651, 0.918, 0.10) }
            GradientStop { position: 1.0; color: "transparent" }
        }
    }

    // GPS uncertainty: a disc on the ground around the car, only while the
    // fix is poor (sensors.gps_acc is 0 when it is good). 7 px per metre
    // across, 5.14 px per metre in depth at the car's feet.
    Rectangle {
        readonly property real r: Math.min(60, sensors.gps_acc)
        visible: sensors.gps_acc > 0
        x: 960 - width / 2; y: 520 - height / 2
        width: r * 14; height: r * 10.3
        radius: height / 2
        color: Theme.d(Qt.rgba(0.353, 0.651, 0.918, 0.10))
        border.width: 1
        border.color: Theme.d(Qt.rgba(0.353, 0.651, 0.918, 0.40))
    }

    // --- car marker (fixed anchor at 960, 520): soft radial glow, dark seat,
    //     swept-wing arrow (white rim + Azul Boreal fill). Grouped so palette
    //     night mode can dim it with everything else ---
    Item {
    anchors.fill: parent
    opacity: 1 - Theme.dim * 0.55
    Canvas {
        x: 898; y: 450; width: 124; height: 124
        onPaint: {
            const ctx = getContext("2d")
            const g = ctx.createRadialGradient(62, 62, 0, 62, 62, 62)
            g.addColorStop(0.0, "rgba(90,166,234,0.84)")
            g.addColorStop(0.25, "rgba(90,166,234,0.47)")
            g.addColorStop(0.5, "rgba(90,166,234,0.21)")
            g.addColorStop(0.75, "rgba(90,166,234,0.05)")
            g.addColorStop(1.0, "rgba(90,166,234,0)")
            ctx.fillStyle = g
            ctx.fillRect(0, 0, 124, 124)
        }
    }
    Rectangle {
        x: 930; y: 482; width: 60; height: 60; radius: 30
        color: Qt.rgba(0, 0, 0, 0.55)
    }
    Shape {
        ShapePath {   // outer silhouette (white rim)
            strokeWidth: -1
            fillColor: Qt.rgba(0.949, 0.957, 0.973, 1.0)
            startX: 960; startY: 481.5
            PathLine { x: 984; y: 540 }
            PathLine { x: 960; y: 530.5 }
            PathLine { x: 936; y: 540 }
            PathLine { x: 960; y: 481.5 }
        }
        ShapePath {   // inner fill (Azul Boreal), inset for an even rim
            strokeWidth: -1
            fillColor: Qt.rgba(0.420, 0.706, 0.945, 1.0)
            startX: 960; startY: 487
            PathLine { x: 979.5; y: 535.5 }
            PathLine { x: 960; y: 527.5 }
            PathLine { x: 940.5; y: 535.5 }
            PathLine { x: 960; y: 487 }
        }
    }
    }

    // --- HUD: wheel speed (bottom-left; the trusted speed source) ---
    Text {
        x: 60; y: 470; width: 320; height: 150
        verticalAlignment: Text.AlignVCenter
        text: Math.round(sensors.wheel_speed_fl_kmh).toString()
        font.family: Theme.fontLight
        font.pixelSize: 130
        color: Theme.gaugeCenter
    }
    Text {
        x: 64; y: 624; width: 320; height: 24
        verticalAlignment: Text.AlignVCenter
        text: "KM/H"
        font.family: Theme.fontMono
        font.pixelSize: 20
        color: Theme.labelAccent
    }
    // the road being driven (the navigator's matched road; fades out off
    // the roads) — a chip bottom-centre, under the car
    Rectangle {
        id: streetChip
        property string shownName: ""
        readonly property bool active: sensors.street_name !== ""
        onActiveChanged: if (active) shownName = sensors.street_name
        Connections {
            target: sensors
            function onStreet_nameChanged() {
                if (sensors.street_name !== "")
                    streetChip.shownName = sensors.street_name
            }
        }
        anchors.horizontalCenter: parent.horizontalCenter
        y: 646
        width: Math.min(640, streetText.implicitWidth + 44)
        height: 46
        radius: 9
        color: Qt.rgba(0.01, 0.03, 0.06, 0.86)
        border.width: 1
        border.color: Theme.d(Qt.rgba(0.353, 0.651, 0.918, 0.60))
        opacity: active ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: 350 } }
        Text {
            id: streetText
            anchors.centerIn: parent
            width: Math.min(implicitWidth, 596)
            elide: Text.ElideRight
            text: streetChip.shownName
            font.family: Theme.fontMain
            font.bold: true
            font.pixelSize: 27
            color: Theme.text
        }
    }

    // next cross street ahead and the distance to it (top centre, in the
    // solid fog band — chip-less like the other HUD corners)
    Item {
        id: cross
        property string shownName: ""
        property string shownDist: ""
        readonly property bool active: sensors.cross_name !== ""
        Connections {
            target: sensors
            function onCross_nameChanged() {
                if (sensors.cross_name !== "")
                    cross.shownName = sensors.cross_name
            }
            function onCross_distChanged() {
                if (sensors.cross_dist !== "")
                    cross.shownDist = sensors.cross_dist
            }
        }
        anchors.horizontalCenter: parent.horizontalCenter
        y: 92
        width: crossRow.width
        height: 44
        opacity: active ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: 300 } }
        Row {
            id: crossRow
            spacing: 14
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: cross.shownDist
                font.family: Theme.fontCondensed
                font.weight: Font.DemiBold
                font.pixelSize: 34
                font.features: ({ "tnum": 1 })
                color: Theme.labelAccent
            }
            Rectangle {
                anchors.verticalCenter: parent.verticalCenter
                width: 1; height: 26
                color: Theme.hairline
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(implicitWidth, 620)
                elide: Text.ElideRight
                text: cross.shownName
                font.family: Theme.fontMain
                font.bold: true
                font.pixelSize: 27
                color: Theme.text
            }
        }
    }

    // compass (top-right): a north needle that turns with the map, and the
    // heading the map is drawn at
    Item {
        x: 1612; y: 60; width: 260; height: 30
        Text {
            id: hdgText
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            text: {
                const hdg = ((map.heading % 360) + 360) % 360
                const card = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][
                    Math.floor(((hdg + 22.5) % 360) / 45)]
                return card + " " + ("00" + (Math.round(hdg) % 360)).slice(-3) + "°"
            }
            font.family: Theme.fontMono
            font.pixelSize: 26
            color: Theme.labelAccent
        }
        Item {
            anchors.right: hdgText.left
            anchors.rightMargin: 14
            anchors.verticalCenter: parent.verticalCenter
            width: 26; height: 26
            rotation: -map.heading
            Rectangle {
                anchors.fill: parent
                radius: 13
                color: "transparent"
                border.width: 1
                border.color: Theme.hairline
            }
            Shape {
                ShapePath {     // the north half of the needle
                    strokeWidth: -1
                    fillColor: Theme.ttRed
                    startX: 13; startY: 2
                    PathLine { x: 17.5; y: 13 }
                    PathLine { x: 8.5; y: 13 }
                    PathLine { x: 13; y: 2 }
                }
                ShapePath {
                    strokeWidth: -1
                    fillColor: Theme.d(Qt.rgba(0.353, 0.651, 0.918, 0.55))
                    startX: 13; startY: 24
                    PathLine { x: 17.5; y: 13 }
                    PathLine { x: 8.5; y: 13 }
                    PathLine { x: 13; y: 24 }
                }
            }
        }
    }
    // a poor fix says so, under the compass
    Text {
        x: 1612; y: 94; width: 260; height: 22
        horizontalAlignment: Text.AlignRight
        visible: sensors.gps_acc > 0
        text: "GPS ±" + Math.round(sensors.gps_acc) + " m"
        font.family: Theme.fontMono
        font.pixelSize: 18
        color: Theme.ttAmber
    }
    // GPS status banner: no module / no fix yet (there is no mock position —
    // the map sits still until a real fix arrives, and this pill says why).
    // Amber like the tell-tales, undimmed at night for the same reason.
    Rectangle {
        visible: sensors.gps_banner !== ""
        anchors.horizontalCenter: parent.horizontalCenter
        y: 356
        width: gpsBannerText.implicitWidth + 56
        height: 46
        radius: height / 2
        color: Qt.rgba(0, 0, 0, 0.72)
        border.color: Theme.ttAmber
        border.width: 1
        Text {
            id: gpsBannerText
            anchors.centerIn: parent
            anchors.horizontalCenterOffset: 2  // optically re-centre (tracking)
            text: sensors.gps_banner
            font.family: Theme.fontMono
            font.pixelSize: 22
            font.letterSpacing: 4
            color: Theme.ttAmber
        }
    }

    // now playing (top-left, inside the horizon fog band)
    NowPlaying {}
}
