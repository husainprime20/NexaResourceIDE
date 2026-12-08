/*
 * Copyright (C) 2020-2021 BlueStack Systems, Inc.
 * All Rights Reserved
 *
 * THIS IS UNPUBLISHED PROPRIETARY SOURCE CODE OF BLUESTACK SYSTEMS, INC.
 * The copyright notice above does not evidence any actual or intended
 * publication of such source code.
 */

import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import QtQuick.Window 2.15
import QtQuick.Shapes 1.12

Window {
    id: iGameControlsToogleHintPopup
    width: iPopupContentRow.implicitWidth
    height: iPopupContentRow.implicitHeight
    color: "transparent"
    flags: Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus
    screen: transientParent.screen

    onClosing: {
        iGameControlsToogleHintPopup.destroy()
    }

    UiRowLayout {
        id: iPopupContentRow
        anchors.left: parent.left
        anchors.right: parent.right
        color: UiTheme.colors.cloudGradientSecondary
        gradient: Gradient {
            orientation: Gradient.Vertical
            GradientStop { position: 0; color: UiTheme.colors.cloudGradientSecondary }
            GradientStop { position: 1; color: UiTheme.colors.cloudGradientPrimary }
        }
        border.color: "#4df3f3f5"
        border.width: 1
        leftPadding: 32
        rightPadding: 32
        topPadding: 16
        bottomPadding: 16
        spacing: 32
        UiImage {
            asset: "GameControlsToogleHint"
            extn: ".png"
            Layout.preferredWidth: 104
            Layout.preferredHeight: 50
        }

        UiColumnLayout {
            Layout.fillWidth: true
            spacing: 4
            Text {
                Layout.fillWidth: true
                text: qsTranslate("QObject", "On-Screen game controls enabled")
                font: UiTheme.fonts.titleSmall
                color: "#f3f3f5"
                wrapMode: Text.Wrap
            }
            UiRowLayout {
                Layout.fillWidth: true
                spacing: 4
                UiRowLayout {
                    radius: 2
                    border.width: 1
                    border.color: "#e6b85c"
                    color: "#66111114"
                    Layout.preferredHeight: 24
                    Text {
                        Layout.margins: 6
                        Layout.alignment: Qt.AlignHCenter
                        font: UiTheme.fonts.titleSmallest
                        color: "#f3f3f5"
                        text: plrBackend.getDisplayComboFromNameCombo(uiBackend.confGetString("bst.shortcut.show_hide_on_screen_controls"))
                    }
                }
                Text {
                    Layout.fillWidth: true
                    font: UiTheme.fonts.bodyMedium
                    color: "#a0a0a9"
                    text: qsTranslate("QObject", "to toggle")
                }
            }
        }

        UiImageButton {
            asset: "CloseIcon"
            pImageWidth: 16
            pImageHeight: 16
            onClicked: {
                iGameControlsToogleHintPopup.close()
            }
        }
    }
}
