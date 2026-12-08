# Scaling Tool
----------
A Maya tool that measures the selected mesh's height, width, and length, and compares each one to a well-known real world object. It can also resize the mesh, either to sizes you type in or drag, or to the size of a real world object.

## Tech Stack
|NAME|VERSION|
|-----|------|
|Maya|2027|
|python|3.13|
|pySide|6|

## Project Structure

- src: Our original code that Python finds and sources.
  - ScalingTool/core/mayaWidget.py: `QMayaWidget`, a PySide6 window that lives inside Maya's main window.
  - ScalingTool/core/mayaUtilities.py: measuring, resizing, unit conversion, and the real world object list (`REAL_WORLD_OBJECTS`).
  - ScalingTool/tools/scaleObject.py: the Scale Object tool and its window.
- assets: Icons for the shelf button (`assets/icons/scaleObject.png` is used if it exists, otherwise Maya's distance tool icon).
- vendor: Code we did not write ourselves (the Maya SDK, for autocomplete in VS Code). It is not included in this repository because it is Autodesk's code. For autocomplete, download the Maya 2027 devkit from Autodesk and copy its Python stubs into `vendor/mayaSDK`. The tool works without it.
- .vscode: VS Code settings. `tasks.json` makes Ctrl+Shift+B send the open file to Maya.
- .env: Tells VS Code where to find `src` and `vendor/mayaSDK`.
- install.mel: Drag and drop into Maya to install the tool.
- maya_vscode_link.py: Sends the file open in VS Code to Maya (Ctrl+Shift+B).

## How to Install
1. Open Maya and pick the shelf tab you want the button on.
2. Drag `install.mel` into the Maya viewport. A button labeled **"Scale"** is added to that shelf. Installing again replaces the old button instead of adding a second one.
3. Click the "Scale" button to open the Scale Object window.

The button remembers where the ScalingTool folder is. If you move or rename the folder, drag `install.mel` into Maya again.

## How to Use

### Measure
Select one or more meshes in the viewport and press "Measure". For each mesh the window shows:
- its Height (Y), Width (X), and Length (Z), in the unit picked in the Units dropdown (centimeters, inches, or feet)
- a Real-World Comparison, e.g. "Height: about the size of an adult human"

### Change Size
1. Select a mesh and press "Change Size". A cyan bounding box appears around the mesh with a corner handle (red, green and blue arrows) on its top corner. The handle is selected and the Move tool is turned on.
2. Resize the mesh in either of these ways:
   - Drag the Move tool's arrows on the corner handle: red = width (X), green = height (Y), blue = length (Z). Dragging the middle square resizes along two axes at once. The opposite side of the box stays in place and the mesh stretches toward the arrow.
   - Type the Height, Width, and Length (in the unit picked in the Units dropdown). The mesh is scaled from its pivot, so it stays in place.

   The mesh and box resize live, and the new size shows in the window ("old -> new") and at the top of the viewport.
3. Press "Apply" to keep the new size (Ctrl+Z undoes it), or "Cancel" to put the mesh back to its original size. Closing the window works like Cancel.

A flat side, like a plane's height, can't be resized. Its box is greyed out and says "flat".

### Real World Object Measurements
Below the Apply and Cancel buttons, pick an object from the dropdown next to the "Real World Object Measurements" button. The mesh is scaled evenly from its pivot, keeping its proportions, so its longest side matches that object's size. Change Size starts automatically if it isn't already on.
- "Real World Object Measurements" previews the size. Pick another object and press it again to try a different size, then press "Apply" or "Cancel".
- "Apply Real World Measurements" resizes to the chosen object and keeps it in one click (Ctrl+Z undoes it).

### Several meshes at once
You can select more than one mesh before pressing "Change Size" or a Real World button.
- Dragging the arrows or typing a size gives every selected mesh that same size.
- The Real World buttons scale each mesh by its own amount, so every mesh keeps its proportions and its longest side matches the object.
- If a mesh and its parent are both selected, only the parent is resized (the child follows it).

### Things to know
- Sizes are measured along the world axes, so rotated meshes may not match the typed size exactly. The tool warns you when you apply a size to a rotated mesh.
- A mesh's size includes any objects parented under it.
- Opening or starting a new scene while changing size stops Change Size.
- To add more comparison objects, edit `REAL_WORLD_OBJECTS` in `src/ScalingTool/core/mayaUtilities.py` (sizes are in centimeters).

## Working on the code from VS Code
1. In Maya's Script Editor (Python tab), open and run `maya_vscode_link.py` to open port 7001. Do this again each time Maya starts.
2. In VS Code, open the ScalingTool folder, then open `src/ScalingTool/tools/scaleObject.py` and press Ctrl+Shift+B. The tool reloads in Maya with your changes. Output and errors show up in Maya's Script Editor.
