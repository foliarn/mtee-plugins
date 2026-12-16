import QtQuick
import Mtee

// The Settings page of the Rekordbox plugin: the jump preroll of the saved transitions. The export
// file is chosen in the save dialog of each export, so the page shows no path (plan 149).
// The core sets workspace and backend after loading, so every binding reads backend with a fallback.
Column {
    id: page

    property var workspace
    property var backend

    objectName: "rekordboxSettingsPage"
    spacing: 8

    Group { title: "Saved transitions" }

    StepperRow {
        objectName: "rekordboxPreroll"
        label: "Jump starts before a saved transition"
        description: "A click on a saved transition plays the recording from this many seconds "
            + "before its moment."
        value: page.backend ? page.backend.prerollSeconds : 10
        from: 0
        to: 120
        step: 1
        onChosen: function (seconds) { page.backend.setPrerollSeconds(seconds) }
    }
}
