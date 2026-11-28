import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window

ApplicationWindow {
    id: window
    width: 1280
    height: 820
    minimumWidth: 1120
    minimumHeight: 800
    visible: false
    color: "#07111d"
    title: "DP-HS-1015 Monitor"
    flags: Qt.Window | Qt.FramelessWindowHint
    onClosing: function(close) { close.accepted = false; backend.hideWindow() }

    property color panel: "#0c1926"
    property color panel2: "#101f2e"
    property color border: "#21384d"
    property color primary: "#f4f8ff"
    property color secondary: "#8da8c0"
    property color blue: "#2994ff"
    property color green: "#42ec82"

    function levelColor(v) {
        if (v < 0) return secondary
        if (v <= 10) return "#ff5364"
        if (v <= 25) return "#ffb648"
        return green
    }

    component AppText: Text {
        color: window.primary
        font.family: "Segoe UI"
        renderType: Text.NativeRendering
    }

    component GlassPanel: Rectangle {
        radius: 22
        color: window.panel
        border.color: window.border
        border.width: 1
    }

    component InfoCard: Rectangle {
        property string iconText: ""
        property string caption: ""
        property string value: ""
        property string detail: ""
        property color accent: window.blue
        radius: 17
        color: mouse.containsMouse ? "#14283a" : "#101f2d"
        border.color: mouse.containsMouse ? Qt.lighter(accent, 1.05) : "#192e40"
        border.width: 1
        Behavior on color { ColorAnimation { duration: 150 } }

        MouseArea { id: mouse; anchors.fill: parent; hoverEnabled: true }
        Rectangle {
            id: iconBox
            x: 15; width: 58; height: 58; radius: 16
            anchors.verticalCenter: parent.verticalCenter
            color: "#0d1d2a"; border.color: "#203a4e"
            AppText { anchors.centerIn: parent; text: parent.parent.iconText; color: parent.parent.accent; font.pixelSize: 27; font.weight: Font.DemiBold }
        }
        Column {
            anchors.left: iconBox.right; anchors.leftMargin: 16
            anchors.right: parent.right; anchors.rightMargin: 10
            anchors.verticalCenter: parent.verticalCenter; spacing: 2
            AppText { text: parent.parent.caption; color: window.secondary; font.pixelSize: 15 }
            AppText { text: parent.parent.value; font.pixelSize: 21; font.weight: Font.DemiBold; elide: Text.ElideRight; width: parent.width }
            AppText { text: parent.parent.detail; color: window.secondary; font.pixelSize: 13; elide: Text.ElideRight; width: parent.width }
        }
    }

    component ActionButton: Button {
        id: control
        property bool primaryAction: false
        implicitHeight: 58
        hoverEnabled: true
        font.family: "Segoe UI"; font.pixelSize: 16; font.weight: Font.DemiBold
        contentItem: AppText {
            text: control.text; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
            color: "#f6f9ff"; font: control.font
        }
        background: Rectangle {
            radius: 14
            border.width: 1
            border.color: control.primaryAction ? "#47afff" : "#30455d"
            gradient: Gradient {
                GradientStop { position: 0; color: control.primaryAction ? (control.hovered ? "#31a3ff" : "#268eff") : (control.hovered ? "#293c53" : "#233248") }
                GradientStop { position: 1; color: control.primaryAction ? "#0877f5" : "#19283a" }
            }
        }
    }

    component RangeButton: Button {
        id: rangeControl
        property int hours: 1
        property bool selected: backend.historyRangeHours === hours
        implicitWidth: text === "3 дня" ? 65 : 51
        implicitHeight: 30
        hoverEnabled: true
        font.family: "Segoe UI"; font.pixelSize: 12; font.weight: Font.DemiBold
        contentItem: AppText {
            text: rangeControl.text; font: rangeControl.font
            horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
            color: rangeControl.selected ? "#ffffff" : window.secondary
        }
        background: Rectangle {
            radius: 9
            color: rangeControl.selected ? "#187fe7" : (rangeControl.hovered ? "#172c3e" : "#10202e")
            border.color: rangeControl.selected ? "#42a5ff" : "#263d50"
        }
        onClicked: backend.setHistoryHours(hours)
    }

    Rectangle {
        anchors.fill: parent
        radius: 18
        color: "#08131f"
        border.color: "#29445b"
        border.width: 1

        Rectangle {
            id: titleBar
            height: 63; anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
            color: "#0a1622"
            border.color: "#172b3d"
            AppText { x: 28; anchors.verticalCenter: parent.verticalCenter; text: "◖"; color: window.blue; font.pixelSize: 31; font.weight: Font.Bold }
            AppText { x: 70; anchors.verticalCenter: parent.verticalCenter; text: "DP-HS-1015 Monitor"; font.pixelSize: 18; font.weight: Font.DemiBold }
            Row {
                anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; anchors.rightMargin: 10; spacing: 2
                Repeater {
                    model: ["—", "□", "×"]
                    delegate: Rectangle {
                        width: 48; height: 42; radius: 8; color: winMouse.containsMouse ? (index === 2 ? "#c42b3b" : "#182839") : "transparent"
                        AppText { anchors.centerIn: parent; text: modelData; color: "#a8bfd3"; font.pixelSize: index === 2 ? 25 : 18 }
                        MouseArea {
                            id: winMouse; anchors.fill: parent; hoverEnabled: true
                            onClicked: {
                                if (index === 0) window.showMinimized()
                                else if (index === 1) window.visibility === Window.Maximized ? window.showNormal() : window.showMaximized()
                                else backend.hideWindow()
                            }
                        }
                    }
                }
            }
            DragHandler { onActiveChanged: if (active) window.startSystemMove() }
        }

        RowLayout {
            anchors.left: parent.left; anchors.right: parent.right
            anchors.top: titleBar.bottom; anchors.bottom: footer.top
            anchors.margins: 14; spacing: 14

            GlassPanel {
                Layout.preferredWidth: 415; Layout.fillHeight: true
                clip: true
                Rectangle {
                    anchors.fill: parent; radius: parent.radius
                    gradient: Gradient {
                        GradientStop { position: 0; color: "#122943" }
                        GradientStop { position: 0.62; color: "#0a1a29" }
                        GradientStop { position: 1; color: "#07131f" }
                    }
                    opacity: 0.92
                }
                Rectangle { width: 360; height: 360; radius: 180; anchors.horizontalCenter: parent.horizontalCenter; y: 42; color: "#123c65"; opacity: 0.32 }
                Canvas {
                    width: 230; height: 200; y: 56
                    anchors.horizontalCenter: parent.horizontalCenter
                    onPaint: {
                        var ctx = getContext("2d");
                        ctx.reset();
                        ctx.lineCap = "round";
                        ctx.strokeStyle = "#71b7f9";
                        ctx.lineWidth = 11;
                        ctx.beginPath();
                        ctx.moveTo(41, 143);
                        ctx.lineTo(41, 104);
                        ctx.arc(115, 104, 74, Math.PI, 0, false);
                        ctx.lineTo(189, 143);
                        ctx.stroke();
                        ctx.fillStyle = "#2a6599";
                        ctx.fillRect(29, 113, 36, 64);
                        ctx.fillRect(165, 113, 36, 64);
                        ctx.fillStyle = "#91ccff";
                        ctx.fillRect(35, 120, 7, 50);
                        ctx.fillRect(188, 120, 7, 50);
                    }
                }
                Rectangle {
                    id: gauge
                    width: 250; height: 250; radius: 125; anchors.horizontalCenter: parent.horizontalCenter; y: 280
                    color: "#081721"; border.width: 14; border.color: window.levelColor(backend.batteryValue)
                    Rectangle { anchors.fill: parent; anchors.margins: 21; radius: width/2; color: "#09151f"; border.color: "#163247" }
                    Column {
                        anchors.centerIn: parent; spacing: 7
                        AppText { anchors.horizontalCenter: parent.horizontalCenter; text: backend.batteryValue < 0 ? "—" : backend.batteryValue + "%"; font.pixelSize: 52; font.weight: Font.Bold }
                        AppText { anchors.horizontalCenter: parent.horizontalCenter; text: "▰"; color: window.levelColor(backend.batteryValue); font.pixelSize: 35 }
                        AppText { anchors.horizontalCenter: parent.horizontalCenter; text: backend.batteryState; color: window.levelColor(backend.batteryValue); font.pixelSize: 17; font.weight: Font.DemiBold }
                    }
                    SequentialAnimation on border.color {
                        running: backend.exactFresh; loops: Animation.Infinite
                        ColorAnimation { to: Qt.lighter(window.levelColor(backend.batteryValue), 1.35); duration: 1000 }
                        ColorAnimation { to: window.levelColor(backend.batteryValue); duration: 1000 }
                    }
                }
                Rectangle {
                    width: 330; height: 68; radius: 24; anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: parent.bottom; anchors.bottomMargin: 52
                    color: "#101f2c"; border.color: "#21394b"
                    Rectangle { x: 22; anchors.verticalCenter: parent.verticalCenter; width: 18; height: 18; radius: 9; color: backend.connected ? window.green : "#ff5364" }
                    Column { x: 58; anchors.verticalCenter: parent.verticalCenter; spacing: 3
                        AppText { text: backend.connected ? "Устройство подключено" : "Устройство не найдено"; font.pixelSize: 16; font.weight: Font.DemiBold }
                        AppText { text: "DP-HS-1015"; color: window.secondary; font.pixelSize: 14 }
                    }
                }
                AppText { anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: parent.bottom; anchors.bottomMargin: 18; text: "W I R E L E S S   F R E E D O M"; color: "#496783"; font.pixelSize: 10 }
            }

            GlassPanel {
                Layout.fillWidth: true; Layout.fillHeight: true
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 18; spacing: 10
                    RowLayout {
                        Layout.fillWidth: true; Layout.minimumHeight: 72; Layout.preferredHeight: 72; Layout.maximumHeight: 72
                        Column { Layout.fillWidth: true; spacing: 3
                            AppText { text: "DP-HS-1015"; font.pixelSize: 41; font.weight: Font.Bold; font.letterSpacing: 1 }
                            AppText { text: "Wireless Headset Monitor"; color: window.secondary; font.pixelSize: 19 }
                        }
                        Rectangle {
                            width: 185; height: 64; radius: 22; color: "#11212e"; border.color: "#213748"
                            Rectangle { x: 20; anchors.verticalCenter: parent.verticalCenter; width: 18; height: 18; radius: 9; color: backend.statusOk ? window.green : "#ffb648" }
                            Column { x: 53; anchors.verticalCenter: parent.verticalCenter; spacing: 1
                                AppText { text: backend.statusOk ? "OK" : "ОЖИДАНИЕ"; color: backend.statusOk ? window.green : "#ffb648"; font.pixelSize: 17; font.weight: Font.Bold }
                                AppText { text: backend.statusShort; color: window.secondary; font.pixelSize: 12 }
                            }
                        }
                    }

                    GridLayout {
                        Layout.fillWidth: true; Layout.minimumHeight: 270; Layout.preferredHeight: 270; Layout.maximumHeight: 270
                        columns: 2; rowSpacing: 9; columnSpacing: 10
                        InfoCard { Layout.fillWidth: true; Layout.minimumHeight: 84; Layout.preferredHeight: 84; Layout.maximumHeight: 84; iconText: "▯"; caption: "Заряд"; value: backend.batteryValue < 0 ? "—" : backend.batteryValue + "%"; detail: backend.batteryDetail; accent: window.green }
                        InfoCard { Layout.fillWidth: true; Layout.minimumHeight: 84; Layout.preferredHeight: 84; Layout.maximumHeight: 84; iconText: "◉"; caption: "Текущий режим"; value: backend.modeValue; detail: backend.modeDetail }
                        InfoCard { Layout.fillWidth: true; Layout.minimumHeight: 84; Layout.preferredHeight: 84; Layout.maximumHeight: 84; iconText: "◷"; caption: "Последний точный замер"; value: backend.exactValue; detail: backend.exactDetail }
                        InfoCard { Layout.fillWidth: true; Layout.minimumHeight: 84; Layout.preferredHeight: 84; Layout.maximumHeight: 84; iconText: "▥"; caption: "Расход"; value: backend.rateValue; detail: backend.rateDetail }
                        InfoCard { Layout.fillWidth: true; Layout.minimumHeight: 84; Layout.preferredHeight: 84; Layout.maximumHeight: 84; iconText: "▣"; caption: "USB-донгл"; value: backend.usbValue; detail: "VID_10D6 / PID_B011" }
                        InfoCard { Layout.fillWidth: true; Layout.minimumHeight: 84; Layout.preferredHeight: 84; Layout.maximumHeight: 84; iconText: "◇"; caption: "HID Details"; value: "HID RX + exact GetBattVal"; detail: "read-only direct query" }
                    }

                    RowLayout {
                        Layout.fillWidth: true; Layout.minimumHeight: 56; Layout.preferredHeight: 56; Layout.maximumHeight: 56; spacing: 10
                        ActionButton { Layout.fillWidth: true; text: "↻   Обновить"; onClicked: backend.refreshNow() }
                        ActionButton { Layout.fillWidth: true; Layout.preferredWidth: 1.25 * implicitWidth; text: "ϟ   Точный заряд сейчас"; primaryAction: true; onClicked: backend.exactNow() }
                        ActionButton { Layout.fillWidth: true; text: "⌁   Диагностика"; onClicked: backend.openDiagnostics() }
                    }

                    GlassPanel {
                        Layout.fillWidth: true; Layout.fillHeight: true; Layout.minimumHeight: 150; radius: 18; color: "#0d1b28"; clip: true
                        Row {
                            x: 18; y: 15; spacing: 10
                            AppText { text: "▥"; color: window.blue; font.pixelSize: 22 }
                            AppText { text: "История заряда"; font.pixelSize: 17; font.weight: Font.DemiBold }
                        }
                        Row {
                            anchors.right: parent.right; anchors.rightMargin: 16; y: 10; spacing: 6
                            RangeButton { text: "1 ч"; hours: 1 }
                            RangeButton { text: "12 ч"; hours: 12 }
                            RangeButton { text: "24 ч"; hours: 24 }
                            RangeButton { text: "3 дня"; hours: 72 }
                        }
                        Canvas {
                            id: chart
                            anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.bottom: parent.bottom
                            anchors.leftMargin: 18; anchors.rightMargin: 18; anchors.topMargin: 49; anchors.bottomMargin: 12
                            property var points: backend.historyPoints
                            onPointsChanged: requestPaint()
                            onWidthChanged: requestPaint(); onHeightChanged: requestPaint()
                            onPaint: {
                                var ctx = getContext("2d"); ctx.reset();
                                var w = width, h = height; if (w <= 0 || h <= 0) return;
                                var left = 43, right = w - 6, top = 6, bottom = h - 25;
                                var plotW = Math.max(1, right-left), plotH = Math.max(1, bottom-top);
                                ctx.strokeStyle = "#263c4e"; ctx.lineWidth = 1; ctx.setLineDash([5, 5]);
                                for (var gy = 0; gy < 3; gy++) { var y = top + gy*plotH/2; ctx.beginPath(); ctx.moveTo(left,y); ctx.lineTo(right,y); ctx.stroke(); }
                                ctx.setLineDash([]); ctx.fillStyle = "#7895ae"; ctx.font = "12px Segoe UI";
                                ctx.fillText("100%", 0, top+5); ctx.fillText("50%", 7, top+plotH/2+5); ctx.fillText("0%", 16, bottom+4);
                                if (!points || points.length < 1) return;
                                var count = points.length, dx = count > 1 ? plotW/(count-1) : 0;
                                function pointX(point, index) { return left + (point.position === undefined ? index*dx : point.position*plotW); }
                                var firstX=pointX(points[0],0), lastX=pointX(points[count-1],count-1);
                                ctx.fillStyle = "rgba(66,236,130,0.10)"; ctx.beginPath(); ctx.moveTo(firstX,bottom);
                                for (var f=0;f<count;f++) { var fx=pointX(points[f],f), fy=top+(1-points[f].level/100)*plotH; ctx.lineTo(fx,fy); }
                                ctx.lineTo(lastX,bottom); ctx.closePath(); ctx.fill();
                                ctx.strokeStyle = window.green; ctx.lineWidth = 2; ctx.beginPath();
                                for (var i=0;i<count;i++) { var x=pointX(points[i],i), y=top+(1-points[i].level/100)*plotH; if(i===0)ctx.moveTo(x,y);else ctx.lineTo(x,y); }
                                ctx.stroke();
                                for (var j=0;j<count;j++) { var px=pointX(points[j],j), py=top+(1-points[j].level/100)*plotH; ctx.fillStyle=window.green;ctx.beginPath();ctx.arc(px,py,j===count-1?6:4,0,Math.PI*2);ctx.fill(); }
                                ctx.fillStyle="#7895ae"; ctx.font="11px Segoe UI";
                                if (count>0) ctx.fillText(points[0].time, Math.max(left,firstX), h-4);
                                if (count>1) { var tw=ctx.measureText(points[count-1].time).width; ctx.fillText(points[count-1].time,Math.min(right-tw,lastX-tw),h-4); }
                            }
                        }
                        AppText { anchors.centerIn: parent; visible: backend.historyPoints.length === 0; text: "История появится после первого точного замера"; color: window.secondary; font.pixelSize: 14 }
                    }
                }
            }
        }

        Rectangle {
            id: footer; height: 72; anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
            color: "#0c1926"; border.color: "#243b4f"
            Row {
                x: 28; anchors.verticalCenter: parent.verticalCenter; spacing: 15
                AppText { text: "⚙"; color: "#a8c0d5"; font.pixelSize: 27 }
                AppText { anchors.verticalCenter: parent.verticalCenter; text: "Запускать вместе с Windows"; font.pixelSize: 15; font.weight: Font.DemiBold }
                Switch { anchors.verticalCenter: parent.verticalCenter; checked: backend.autostart; onToggled: backend.setAutostart(checked) }
            }
            Row {
                anchors.right: parent.right; anchors.rightMargin: 28; anchors.verticalCenter: parent.verticalCenter; spacing: 12
                AppText { text: "ⓘ"; color: window.secondary; font.pixelSize: 23 }
                AppText { text: "Точка в иконке означает свежий точный замер.\nВ режиме 2.4G заряд читается напрямую из USB-донгла."; color: window.secondary; font.pixelSize: 12; lineHeight: 1.25 }
            }
        }
    }

    Connections { target: backend; function onRequestShow() { window.show(); window.raise(); window.requestActivate() } function onRequestHide() { window.hide() } }
    Component.onCompleted: backend.windowReady()
}
