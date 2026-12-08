import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import QtQuick.Window 2.15

Item {
    // The loader for your boot video
    Loader {
        id: pv
        objectName: "bsiBootLoader"
        z: -1
        anchors.fill: parent
        source: "file:///C:/Program%20Files/BlueStacks_msi5/Assets/BootVideo.qml"
    }
    
    clip: true
}