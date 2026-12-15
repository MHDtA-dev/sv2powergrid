import java.nio.file.*;
import java.util.*;
import net.minecraft.core.BlockPos;
import net.minecraft.nbt.*;
import org.patryk3211.powergrid.circuits.schematic.CircuitSchematic;
import org.patryk3211.powergrid.electricity.wire.*;

/** Independently resolve generated structure endpoints using the pinned Power Grid classes. */
public class WorldCheck {
    public static void main(String[] args) throws Exception {
        CompoundTag root;
        try (var stream = Files.newInputStream(Path.of(args[0]))) {
            root = NbtIo.readCompressed(stream);
        }
        var offset = new BlockPos(-31, 76, 109);
        var counts = new HashMap<BlockPos,Integer>();
        var blocks = root.getList("blocks",Tag.TAG_COMPOUND);
        for (int i=0; i<blocks.size(); i++) {
            var entry = blocks.getCompound(i);
            var pos = entry.getList("pos",Tag.TAG_INT);
            var data = entry.getCompound("nbt");
            int count = 1;
            if (data.getString("id").equals("powergrid:circuit_board")) {
                var tag = data.getCompound("Schematic");
                var board = CircuitSchematic.fromNbt(tag);
                if (board.components().size()!=tag.getList("Components",Tag.TAG_COMPOUND).size())
                    throw new AssertionError("Dropped board component");
                count = 0;
                for (var placed : board.components()) {
                    var nodes = new HashSet<Integer>();
                    for (var pad : placed.footprint().getPads().values())
                        if (pad.nodeIndex() >= 0 && placed.component.isExternalNode(pad.nodeIndex()))
                            nodes.add(pad.nodeIndex());
                    count += nodes.size();
                }
            } else if (!data.getString("id").equals("powergrid:wire_connector")) {
                throw new AssertionError("Unexpected world block");
            }
            counts.put(offset.offset(pos.getInt(0),pos.getInt(1),pos.getInt(2)),count);
        }
        var wires = root.getList("entities",Tag.TAG_COMPOUND);
        for (int i=0;i<wires.size();i++) {
            var data = wires.getCompound(i).getCompound("nbt");
            for (var key : List.of("Endpoint1","Endpoint2")) {
                var endpoint = (BlockWireEndpoint) WireEndpointType.deserialize(data.getCompound(key)).makeOffset(offset);
                var count = counts.get(endpoint.getPos());
                if (count==null || endpoint.getTerminal()<0 || endpoint.getTerminal()>=count)
                    throw new AssertionError("Unresolved terminal on wire "+i);
            }
        }
        System.out.println("Resolved both endpoints of "+wires.size()+" wires across "+counts.size()+" blocks");
    }
}
