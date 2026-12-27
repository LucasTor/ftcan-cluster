import QtQuick

// One tag on the map: a street name, a route number, a place name or a fuel
// station. MapItem (map_item.py) owns a pool of these — it sets text / kind /
// shown a few times a second and moves x / y / scale every frame, so nothing
// here is bound to the sensors. (x, y) is the point of the ground the tag is
// pinned to; the tag is centred on it.
Item {
    id: tag
    objectName: "mapLabel"
    property string text: ""
    property string kind: "road"    // road | ref | city | town | hood | fuel
    property bool shown: false
    readonly property bool isPlace: kind === "city" || kind === "town"
                                    || kind === "hood"
    width: 0; height: 0
    opacity: shown ? 1 : 0
    visible: opacity > 0.01
    Behavior on opacity {
        enabled: tag.parent ? tag.parent.visible : false
        NumberAnimation { duration: 280 }
    }

    // street names, route numbers, fuel: a chip
    Rectangle {
        visible: !tag.isPlace
        anchors.centerIn: parent
        width: row.width + 22
        height: 30
        radius: 6
        color: tag.kind === "ref" ? Theme.d(Qt.rgba(0.353, 0.651, 0.918, 1.0))
                                  : Qt.rgba(0.01, 0.03, 0.06, 0.82)
        border.width: 1
        border.color: tag.kind === "fuel" ? Theme.d(Qt.rgba(1.0, 0.69, 0.18, 0.75))
                                          : Theme.d(Qt.rgba(0.353, 0.651, 0.918, 0.55))
        Row {
            id: row
            anchors.centerIn: parent
            spacing: 6
            Text {
                visible: tag.kind === "fuel"
                anchors.verticalCenter: parent.verticalCenter
                text: "\u{F0298}"       // gas-station
                font.family: Theme.fontIcons
                font.pixelSize: 20
                color: Theme.d(Qt.rgba(1.0, 0.69, 0.18, 1.0))
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: tag.text.toUpperCase()
                font.family: Theme.fontCondensed
                font.weight: Font.DemiBold
                font.pixelSize: 22
                font.letterSpacing: 0.8
                color: tag.kind === "ref" ? "#04121f"
                                          : Theme.d(Qt.rgba(0.87, 0.92, 0.98, 1.0))
            }
        }
    }

    // towns and neighbourhoods: bare wide-spaced capitals, like a map sheet
    Text {
        visible: tag.isPlace
        anchors.centerIn: parent
        text: tag.text.toUpperCase()
        font.family: Theme.fontCondensed
        font.weight: Font.DemiBold
        font.pixelSize: tag.kind === "city" ? 34 : tag.kind === "town" ? 28 : 21
        font.letterSpacing: tag.kind === "hood" ? 4 : 7
        color: Theme.d(Qt.rgba(0.353, 0.651, 0.918,
                               tag.kind === "hood" ? 0.62 : 0.9))
        style: Text.Outline
        styleColor: Qt.rgba(0, 0, 0, 0.85)
    }
}
