package org.patryk3211.powergrid.circuits.components;
import java.util.Map;
import net.minecraft.resources.ResourceLocation;
import org.patryk3211.powergrid.circuits.schematic.ComponentFootprint.Builder;
/** Headless replacement for the loader-specific registry. Footprints from Components.java. */
public class ComponentRegistry {
    private static final Map<String,Component> PARTS = Map.of(
        "powergrid:connector", new ConnectorComponent(new Builder(3,3).addPad(1,1,0).build()),
        "powergrid:via", new ViaComponent(new Builder(1,1).addPad(0,0).build()),
        "powergrid:relay", new RelayComponent(new Builder(4,3).addPad(0,0,0).addPad(0,2,1)
            .addPad(2,0,2).addPad(3,1,3).addPad(2,2,4).build()));
    public static Component get(ResourceLocation id) { return java.util.Objects.requireNonNull(PARTS.get(id.toString())); }
    public static ResourceLocation getId(Component component) {
        return new ResourceLocation(PARTS.entrySet().stream().filter(e -> e.getValue()==component)
            .findFirst().orElseThrow().getKey());
    }
}
