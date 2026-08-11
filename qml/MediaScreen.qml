import QtQuick

// ACC head-unit mode: the car is off (ignition line dead, CAN silent) but the
// Pi runs on ACC, so the cluster becomes a fullscreen OEM-style now-playing —
// album cover left; title / artist / album and a progress bar right. The
// progress position (sensors.media_pos) is extrapolated Python-side between
// AVRCP events. Shown/hidden by Main.qml on sensors.acc_mode; of the global
// overlays only the clock stays above it (the tell-tale row hides in ACC).
Rectangle {
    id: screen
    width: Theme.windowWidth
    height: Theme.windowHeight
    color: Theme.bg

    readonly property bool hasTrack: sensors.bt_connected
                                     && sensors.track_title !== ""
    readonly property bool paused: sensors.track_status === "paused"

    function fmt(s) {
        s = Math.max(0, Math.floor(s))
        return Math.floor(s / 60) + ":" + ("0" + (s % 60)).slice(-2)
    }

    // ---- playing: cover left, track info + progress right ----
    Item {
        anchors.fill: parent
        opacity: screen.hasTrack ? 1 : 0
        visible: opacity > 0.01
        Behavior on opacity { NumberAnimation { duration: 400 } }

        Rectangle {   // album cover (real art when fetched, placeholder disc)
            x: 160; y: 140
            width: 440; height: 440
            color: Qt.rgba(1, 1, 1, 0.05)
            border.width: 1
            border.color: Theme.hairline
            Image {
                id: cover
                anchors.fill: parent
                anchors.margins: 1
                source: sensors.track_art_path
                        ? "file://" + sensors.track_art_path : ""
                fillMode: Image.PreserveAspectCrop
                asynchronous: true
                smooth: true
                opacity: status === Image.Ready ? 1 : 0
                visible: opacity > 0.01
                Behavior on opacity { NumberAnimation { duration: 350 } }
            }
            Text {
                anchors.centerIn: parent
                opacity: 1 - cover.opacity
                visible: opacity > 0.01
                text: String.fromCodePoint(sensors.media_art_icon)
                font.family: Theme.fontIcons
                font.pixelSize: 180
                color: Theme.labelDim
            }
        }

        Item {   // track info column
            x: 690; y: 140
            width: 1090; height: 440

            Text {   // source line, like an OEM unit's "BT AUDIO"
                y: 8
                width: parent.width
                elide: Text.ElideRight
                text: "BLUETOOTH · " + (sensors.bt_device || "").toUpperCase()
                font.family: Theme.fontMono
                font.pixelSize: 22
                color: Theme.labelDim
            }
            Text {
                id: title
                y: 68
                width: parent.width
                elide: Text.ElideRight
                text: sensors.track_title
                font.family: Theme.fontMain
                font.bold: true
                font.pixelSize: 58
                color: Theme.value
            }
            Text {
                y: 160
                width: parent.width
                elide: Text.ElideRight
                text: sensors.track_artist
                font.family: Theme.fontMono
                font.pixelSize: 34
                color: Theme.labelAccent
            }
            Text {
                y: 212
                width: parent.width
                elide: Text.ElideRight
                text: sensors.track_album
                font.family: Theme.fontMono
                font.pixelSize: 24
                color: Theme.unitDim
            }

            Rectangle {   // progress track
                id: bar
                y: 330
                width: parent.width
                height: 6
                radius: 3
                color: Qt.rgba(1, 1, 1, 0.08)
                Rectangle {   // fill
                    width: sensors.track_duration_s > 0
                           ? bar.width * Math.min(
                                 1, sensors.media_pos / sensors.track_duration_s)
                           : 0
                    height: bar.height
                    radius: bar.radius
                    color: Theme.accent
                }
            }
            Text {
                y: 352
                text: screen.fmt(sensors.media_pos)
                font.family: Theme.fontMono
                font.pixelSize: 22
                color: Theme.labelAccent
            }
            Text {   // pause marker sits between the times, OEM style
                y: 348
                anchors.horizontalCenter: parent.horizontalCenter
                visible: screen.paused
                text: String.fromCodePoint(0xF03E4)   // MDI pause
                font.family: Theme.fontIcons
                font.pixelSize: 28
                color: Theme.labelDim
            }
            Text {
                y: 352
                anchors.right: parent.right
                text: sensors.track_duration_s > 0
                      ? screen.fmt(sensors.track_duration_s) : "--:--"
                font.family: Theme.fontMono
                font.pixelSize: 22
                color: Theme.unitDim
            }
        }
    }

    // ---- idle: nothing playing / no phone ----
    Item {
        anchors.fill: parent
        opacity: screen.hasTrack ? 0 : 1
        visible: opacity > 0.01
        Behavior on opacity { NumberAnimation { duration: 400 } }

        Column {
            anchors.centerIn: parent
            spacing: 18
            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                text: String.fromCodePoint(0xF00AF)   // MDI bluetooth
                font.family: Theme.fontIcons
                font.pixelSize: 110
                color: Theme.labelDim
            }
            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                text: "BLUETOOTH"
                font.family: Theme.fontMain
                font.bold: true
                font.pixelSize: 44
                color: Theme.value
            }
            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                text: sensors.bt_connected
                      ? (sensors.bt_device || "PHONE") + " connected"
                      : "waiting for phone"
                font.family: Theme.fontMono
                font.pixelSize: 24
                color: Theme.labelDim
            }
        }
    }
}
