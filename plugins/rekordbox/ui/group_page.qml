import QtQuick
import QtQuick.Controls.Basic
import Mtee

// The page of one transitions group (plan 148, P5), laid out after the reference list: a header
// like a local playlist, then one block per transition, newest first in Saved transitions. A block
// is a row (a cover tile, "A → B", the time in the accent colour and the recording title, the "…"
// menu) and, under it, the note in a box when there is one. A click on the row plays the recording
// from a little before the moment; a click on the note, or "Edit note", edits it in place: Enter
// saves (Shift+Enter starts a line), leaving the field saves, Escape cancels.
//
// The core sets workspace, tab, groupId, groupIndex, bottomInset and backend after loading. The
// group is ``tab.ref``; ``groupId`` is the window, which is not used here. The page reads the
// backend again when it emits ``changed``.
Rectangle {
    id: page

    property var workspace
    property var tab
    property string groupId: ""
    property int groupIndex: 0
    property int bottomInset: 0
    property var backend

    property var rows: []
    property var groups: []
    property string editingId: ""
    property string pendingId: ""

    readonly property string currentId: page.tab ? String(page.tab.ref) : ""
    readonly property var currentGroup: page.findGroup(page.currentId)
    readonly property bool fixedGroup: page.currentGroup ? page.currentGroup.fixed === true : false
    // The side padding of the playlist page: 24, or 12 on a narrow window.
    readonly property int pad: scroller.width < 600 ? 12 : 24

    objectName: "transitionsPage"
    color: Theme.editor

    function findGroup(id) {
        for (const group of page.groups) {
            if (group.id === id)
                return group
        }
        return null
    }

    function reload() {
        if (!page.backend || page.currentId.length === 0) {
            page.rows = []
            page.groups = []
            return
        }
        page.groups = page.backend.groups
        page.rows = page.backend.items(page.currentId)
    }

    function beginNote(id) {
        page.editingId = id
    }

    function commitNote(id, text) {
        // Enter, then the field losing focus, both call this: only the first one saves.
        if (page.editingId !== id)
            return
        page.editingId = ""
        page.backend.setNote(id, text)
    }

    // The menu of a row: right-click on the row and the "..." button open the same one. Remove
    // (or Delete in Saved transitions) comes before the moves, which stay at the end.
    function menuGroups(item) {
        const index = page.rows.findIndex(row => row.id === item.id)
        const userGroups = page.groups.filter(group => !group.fixed)
        const first = [
            { "id": "play", "label": "Play", "icon": "play" }
        ]
        if (userGroups.length > 0) {
            first.push({
                "id": "add",
                "label": "Add to group",
                "submenu": userGroups.map(group => ({
                    "id": "group:" + group.id,
                    "label": group.name,
                    "icon": item.groups.indexOf(group.id) >= 0 ? "check" : ""
                }))
            })
        }
        first.push({ "id": "note", "label": item.note ? "Edit note" : "Add note" })
        first.push({ "id": "mix", "label": "Go to mix" })
        const remove = page.fixedGroup
            ? [{ "id": "delete", "label": "Delete", "danger": true }]
            : [{ "id": "remove", "label": "Remove from this group" }]
        return [
            { "id": "first", "items": first },
            { "id": "last", "items": remove },
            { "id": "order", "items": [
                { "id": "up", "label": "Move up", "enabled": index > 0 },
                { "id": "down", "label": "Move down", "enabled": index < page.rows.length - 1 }
            ] }
        ]
    }

    function buildMenu(item) {
        menu.entry = item
        menu.groups = page.menuGroups(item)
    }

    function openMenu(anchorItem, item, x, y) {
        page.buildMenu(item)
        menu.popup(anchorItem, x, y)
    }

    // The drag of a transition row onto a group row of the Transitions pane (plan 149). The
    // session item is the drag source: it carries the transition id, and the groups section
    // accepts the key.
    function beginDrag(transitionId, title) {
        dragSession.dragPayload = transitionId
        dragSession.dragTitle = title
        dragSession.dragging = true
    }

    function moveDrag(anchorItem, x, y) {
        const point = anchorItem.mapToItem(dragSession.parent, x, y)
        dragSession.x = point.x + 12
        dragSession.y = point.y + 12
    }

    function endDrag(dropped) {
        if (!dragSession.dragging)
            return
        if (dropped)
            dragSession.Drag.drop()
        else
            dragSession.Drag.cancel()
        dragSession.dragging = false
    }

    function chosen(actionId, item) {
        if (actionId === "play") {
            page.backend.jump(item.id)
        } else if (actionId === "mix") {
            page.backend.revealTrack(item.id)
        } else if (actionId === "note") {
            page.beginNote(item.id)
        } else if (actionId === "up") {
            page.backend.move(item.id, page.currentId, -1)
        } else if (actionId === "down") {
            page.backend.move(item.id, page.currentId, 1)
        } else if (actionId === "remove") {
            page.backend.removeFromGroup(item.id, page.currentId)
        } else if (actionId === "delete") {
            page.pendingId = item.id
            confirmDelete.open()
        } else if (actionId.indexOf("group:") === 0) {
            const groupId = actionId.substring(6)
            if (item.groups.indexOf(groupId) >= 0)
                page.backend.removeFromGroup(item.id, groupId)
            else
                page.backend.addToGroup(item.id, groupId)
        }
    }

    onTabChanged: page.reload()
    // The core sets ``tab`` after the load; the group id follows it, then the page reads again.
    onCurrentIdChanged: page.reload()
    onBackendChanged: page.reload()
    Component.onCompleted: page.reload()

    Connections {
        target: page.backend
        ignoreUnknownSignals: true
        function onChanged() { page.reload() }
    }

    ActionMenu {
        id: menu
        objectName: "transitionMenu"
        property var entry: ({})
        onTriggered: (actionId) => page.chosen(actionId, menu.entry)
    }

    ConfirmDialog {
        id: confirmDelete
        objectName: "transitionDeleteConfirm"
        title: "Delete this transition?"
        text: "It leaves Saved transitions and every other group. It cannot be undone."
        buttons: [
            { "key": "cancel", "label": "Cancel", "kind": "ghost" },
            { "key": "delete", "label": "Delete", "kind": "danger" }
        ]
        onAnswered: (key) => {
            if (key === "delete")
                page.backend.delete(page.pendingId)
        }
    }

    // The drag source of the transition rows, drawn over the window while a row is dragged. The
    // groups section of the Transitions pane takes the drop (Drag.keys and dragPayload).
    Item {
        id: dragSession
        objectName: "transitionDragSource"
        parent: Overlay.overlay
        width: 260
        height: 36
        enabled: false
        property string dragPayload: ""
        property string dragTitle: ""
        property bool dragging: false
        readonly property var dragKeys: ["rekordbox.transition"]
        Drag.active: dragSession.dragging
        Drag.source: dragSession
        Drag.keys: dragSession.dragKeys
        Drag.hotSpot.x: 0
        Drag.hotSpot.y: 0

        Rectangle {
            anchors.fill: parent
            visible: dragSession.dragging
            radius: Theme.radius
            color: Theme.surface
            border.width: 1
            border.color: Theme.separator
            Text {
                objectName: "transitionDragTitle"
                x: 12
                width: parent.width - 24
                anchors.verticalCenter: parent.verticalCenter
                elide: Text.ElideRight
                text: dragSession.dragTitle
                color: Theme.textPrimary
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSecondary
                font.weight: Font.DemiBold
            }
        }
    }

    Flickable {
        id: scroller
        anchors.fill: parent
        anchors.bottomMargin: page.bottomInset
        contentHeight: body.implicitHeight + 48
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        WheelScrollHandler { flickable: scroller }
        ScrollBar.vertical: ThinScrollBar {}

        // Left aligned like the playlist page: the header and the list start at the same x and
        // fill the width. Nothing is centred.
        Column {
            id: body
            x: page.pad
            y: 24
            width: scroller.width - 2 * page.pad
            spacing: 0

            SectionLabel {
                text: "Transitions"
            }

            Text {
                objectName: "transitionsGroupTitle"
                width: parent.width
                elide: Text.ElideRight
                text: page.currentGroup ? page.currentGroup.name : ""
                color: Theme.textPrimary
                font.family: Theme.displayFontFamily
                font.pixelSize: Theme.fontSizeHeading
                font.weight: Font.DemiBold
            }

            Text {
                objectName: "transitionsCount"
                width: parent.width
                text: page.rows.length === 1 ? "1 transition" : page.rows.length + " transitions"
                color: Theme.textSecondary
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSecondary
            }

            Item {
                width: parent.width
                height: 20
            }

            Text {
                objectName: "transitionsEmpty"
                visible: page.rows.length === 0
                width: parent.width
                horizontalAlignment: Text.AlignLeft
                wrapMode: Text.WordWrap
                topPadding: 48
                text: "No transitions yet. Press Ctrl+T while a recording plays."
                color: Theme.textSecondary
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
            }

            Repeater {
                model: page.rows

                delegate: Item {
                    id: entry

                    required property var modelData

                    readonly property bool editing: page.editingId === modelData.id
                    readonly property string letter: {
                        const source = String(modelData.recording || modelData.title || "?")
                        return source.charAt(0).toUpperCase()
                    }

                    width: body.width
                    height: layout.implicitHeight + 22

                    onEditingChanged: {
                        if (editing) {
                            editor.text = String(entry.modelData.note || "")
                            Qt.callLater(function () { editor.forceActiveFocus() })
                        }
                    }

                    Column {
                        id: layout
                        width: parent.width
                        spacing: 8

                        Item {
                            id: row
                            objectName: "transitionRow"
                            width: parent.width
                            height: 56

                            Rectangle {
                                anchors.fill: parent
                                radius: Theme.radiusControl
                                color: rowMouse.containsMouse ? Theme.surface : "transparent"
                            }

                            // A click plays the recording; a right-click opens the menu; a press
                            // and a move of more than a few pixels drags the transition onto a
                            // group of the Transitions pane instead (no click after a drag).
                            MouseArea {
                                id: rowMouse
                                objectName: "transitionRowMouse"
                                anchors.fill: parent
                                hoverEnabled: true
                                acceptedButtons: Qt.LeftButton | Qt.RightButton
                                cursorShape: Qt.PointingHandCursor
                                property real pressX: 0
                                property real pressY: 0
                                property bool moved: false

                                onPressed: (mouse) => {
                                    rowMouse.pressX = mouse.x
                                    rowMouse.pressY = mouse.y
                                    rowMouse.moved = false
                                }
                                onPositionChanged: (mouse) => {
                                    if (!(rowMouse.pressedButtons & Qt.LeftButton))
                                        return
                                    const dx = mouse.x - rowMouse.pressX
                                    const dy = mouse.y - rowMouse.pressY
                                    if (!rowMouse.moved) {
                                        if (Math.sqrt(dx * dx + dy * dy) < 8)
                                            return
                                        rowMouse.moved = true
                                        page.beginDrag(entry.modelData.id, entry.modelData.title)
                                    }
                                    page.moveDrag(rowMouse, mouse.x, mouse.y)
                                }
                                onReleased: page.endDrag(true)
                                onCanceled: page.endDrag(false)
                                onClicked: (mouse) => {
                                    if (mouse.button === Qt.RightButton)
                                        page.openMenu(row, entry.modelData, mouse.x, mouse.y)
                                    else if (!rowMouse.moved)
                                        page.backend.jump(entry.modelData.id)
                                }
                            }

                            Rectangle {
                                id: tile
                                objectName: "transitionCover"
                                x: 4
                                anchors.verticalCenter: parent.verticalCenter
                                width: 48
                                height: 48
                                radius: Theme.radiusCover
                                color: Theme.selection

                                // The recording's cover; the letter shows while it loads or when it has none.
                                Image {
                                    id: cover
                                    objectName: "transitionCoverImage"
                                    anchors.fill: parent
                                    source: entry.modelData.coverUrl || ""
                                    sourceSize.width: 96
                                    sourceSize.height: 96
                                    fillMode: Image.PreserveAspectCrop
                                    asynchronous: true
                                    visible: status === Image.Ready
                                }

                                Text {
                                    visible: cover.status !== Image.Ready
                                    anchors.centerIn: parent
                                    text: entry.letter
                                    color: Theme.textPrimary
                                    font.family: Theme.displayFontFamily
                                    font.pixelSize: Theme.fontSizeHeading
                                    font.weight: Font.DemiBold
                                }
                            }

                            Column {
                                anchors.left: tile.right
                                anchors.leftMargin: 12
                                anchors.right: menuButton.left
                                anchors.rightMargin: 8
                                anchors.verticalCenter: parent.verticalCenter
                                spacing: 2

                                Text {
                                    objectName: "transitionTitle"
                                    width: parent.width
                                    elide: Text.ElideRight
                                    text: entry.modelData.title
                                    color: Theme.textPrimary
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fontSizeBody
                                    font.weight: Font.DemiBold
                                }

                                Row {
                                    width: parent.width

                                    Text {
                                        id: timeText
                                        objectName: "transitionTime"
                                        text: entry.modelData.subtitleTime
                                        color: Theme.primary
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeSecondary
                                    }

                                    Text {
                                        id: separator
                                        text: "  •  "
                                        color: Theme.textSecondary
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeSecondary
                                    }

                                    Text {
                                        objectName: "transitionRecording"
                                        width: Math.max(0, parent.width - timeText.implicitWidth
                                            - separator.implicitWidth)
                                        elide: Text.ElideRight
                                        text: entry.modelData.recording
                                        color: Theme.textSecondary
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeSecondary
                                    }
                                }
                            }

                            IconButton {
                                id: menuButton
                                objectName: "transitionMenuButton"
                                anchors.right: parent.right
                                anchors.rightMargin: 4
                                anchors.verticalCenter: parent.verticalCenter
                                icon: "more"
                                tip: "More"
                                onClicked: page.openMenu(menuButton, entry.modelData, 0, menuButton.height)
                            }
                        }

                        Rectangle {
                            id: noteBox
                            objectName: "transitionNote"
                            visible: !entry.editing && String(entry.modelData.note || "").length > 0
                            width: parent.width
                            height: noteText.implicitHeight + 24
                            radius: Theme.radius
                            color: Theme.surface

                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.IBeamCursor
                                onClicked: page.beginNote(entry.modelData.id)
                            }

                            Text {
                                id: noteText
                                x: 12
                                y: 12
                                width: parent.width - 24
                                wrapMode: Text.WordWrap
                                text: String(entry.modelData.note || "")
                                color: Theme.textPrimary
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeBody
                            }
                        }

                        TextArea {
                            id: editor
                            objectName: "transitionNoteEditor"
                            visible: entry.editing
                            width: parent.width
                            padding: 12
                            wrapMode: TextEdit.Wrap
                            color: Theme.textPrimary
                            placeholderText: "Note"
                            placeholderTextColor: Theme.textMuted
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeBody
                            background: Rectangle {
                                radius: Theme.radius
                                color: Theme.surface
                                border.width: 1
                                border.color: editor.activeFocus ? Theme.focus : Theme.surface
                            }

                            Keys.onReturnPressed: (event) => {
                                if (event.modifiers & Qt.ShiftModifier) {
                                    event.accepted = false
                                    return
                                }
                                event.accepted = true
                                page.commitNote(entry.modelData.id, editor.text)
                            }
                            Keys.onEnterPressed: (event) => {
                                event.accepted = true
                                page.commitNote(entry.modelData.id, editor.text)
                            }
                            Keys.onEscapePressed: (event) => {
                                event.accepted = true
                                if (page.editingId === entry.modelData.id)
                                    page.editingId = ""
                            }
                            onActiveFocusChanged: {
                                if (!activeFocus && entry.editing)
                                    page.commitNote(entry.modelData.id, editor.text)
                            }
                        }
                    }
                }
            }
        }
    }
}
