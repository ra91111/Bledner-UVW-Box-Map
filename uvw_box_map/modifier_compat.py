# SPDX-License-Identifier: GPL-3.0-or-later
"""Geometry Nodes modifier input access for Blender 4.5–5.1 and 5.2+.

Use the actual modifier inputs, never the shared node group's defaults.
Keep Blender-specific layout bindings here as well as read/write access.
"""


def _inputs(modifier):
    # The new RNA input collection is introduced in Blender 5.2.
    return getattr(getattr(modifier, "properties", None), "inputs", None)


def binding(modifier, identifier):
    """Return the data and RNA property path for UILayout.prop/prop_search."""
    inputs = _inputs(modifier)
    if inputs is not None:
        return getattr(inputs, identifier), "value"
    # Generated identifiers are usually Socket_N; escape for RNA paths anyway.
    escaped = identifier.replace("\\", "\\\\").replace('"', '\\"')
    return modifier, '["' + escaped + '"]'


def read(modifier, identifier):
    inputs = _inputs(modifier)
    if inputs is not None:
        return getattr(inputs, identifier).value
    return modifier[identifier]


def write(modifier, identifier, value):
    """Set only changed values. Legacy ID-property edits require an update tag."""
    inputs = _inputs(modifier)
    if inputs is not None:
        slot = getattr(inputs, identifier)
        old = slot.value
    else:
        old = modifier[identifier]
    if isinstance(value, (tuple, list)):
        if tuple(old) == tuple(value):
            return False
    elif old == value:
        return False
    if inputs is not None:
        slot.value = value
    else:
        # Preserve numeric scalar type and array storage from the original
        # interface-generated property (legacy booleans can be ints).
        if isinstance(old, bool):
            value = bool(value)
        elif isinstance(old, int):
            value = int(value)
        elif isinstance(old, float):
            value = float(value)
        elif isinstance(value, (tuple, list)):
            # Update the existing IDPropertyArray instead of replacing its
            # precision/type metadata. GN Size/Offset/Rotation are fixed-size.
            if len(old) == len(value):
                for index, component in enumerate(value):
                    old[index] = component
                modifier.id_data.update_tag()
                return True
        modifier[identifier] = value
        modifier.id_data.update_tag()
    return True
