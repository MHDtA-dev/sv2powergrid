import java.nio.file.*;
import java.util.*;
import net.minecraft.nbt.*;
import org.patryk3211.powergrid.circuits.schematic.*;
import com.google.gson.*;
/** Read a real board and compare upstream findNodeBundles() to the design terminal sets. */
public class FormatCheck {
    public static void main(String[] args) throws Exception {
        if (Files.isDirectory(Path.of(args[0]))) {
            try(var files=Files.walk(Path.of(args[0]))) {
                for(var board:files.filter(p->p.toString().endsWith(".nbt")).sorted().toList()) {
                    if (args.length==1) {
                        main(new String[]{board.toString()});
                    } else {
                        var relative = Path.of(args[0]).relativize(board);
                        var base = board.getFileName().toString().replaceFirst("\\.nbt$","");
                        var ir = relative.getNameCount()==1
                            ? Path.of(args[1],base,"routed.json")
                            : Path.of(args[1],relative.getName(0).toString(),base+".routed.json");
                        main(new String[]{board.toString(),ir.toString()});
                    }
                }
            }
            return;
        }
        CompoundTag root;
        try (var stream = Files.newInputStream(Path.of(args[0]))) { root = NbtIo.readCompressed(stream); }
        var board = CircuitSchematic.fromNbt(root);
        if (board.components().size()!=root.getList("Components",10).size())
            throw new AssertionError("Dropped components");
        var prefix = new CircuitSchematic();
        var packed = board.serializeNbt();
        for (int i=0;i<board.components().size();i++) {
            var p=board.components().get(i);
            if(!prefix.canPlace(p,p.x,p.y)) throw new AssertionError("Illegal placement " + i);
            prefix.placeComponent(p,p.x,p.y);
            var before=root.getList("Components",10).getCompound(i);
            var after=packed.getList("Components",10).getCompound(i);
            for(var key:List.of("Id","X","Y"))
                if(!before.get(key).equals(after.get(key))) throw new AssertionError(key+" changed");
            var props=before.getCompound("Properties");
            for(var key:props.getAllKeys())
                if(!props.get(key).equals(after.getCompound("Properties").get(key)))
                    throw new AssertionError("Property changed: "+key);
        }
        var roundtrip = CircuitSchematic.fromNbt(packed);
        var actual = new HashSet<Set<String>>();
        for (var group : roundtrip.findNodeBundles()) {
            var points = new HashSet<String>();
            for (var pin : group) points.add(roundtrip.getId(pin.placed())+"."+pin.pad());
            actual.add(points);
        }
        if (args.length>1) {
            var nets = new HashMap<String,Set<String>>();
            var parts = JsonParser.parseString(Files.readString(Path.of(args[1]))).getAsJsonObject().getAsJsonArray("parts");
            for (int i=0;i<parts.size();i++) {
                var part=parts.get(i).getAsJsonObject();
                if(part.get("kind").getAsString().equals("via")) continue;
                var pins=part.getAsJsonArray("nets");
                for(int j=0;j<pins.size();j++)
                    nets.computeIfAbsent(pins.get(j).getAsString(),k->new HashSet<>()).add(i+"."+j);
            }
            var expected=new HashSet<>(nets.values());
            expected.removeIf(s->s.size()<2);
            if (!actual.equals(expected)) throw new AssertionError("Upstream terminal bundles differ from electrical IR");
        }
        System.out.println(args[0]+": "+board.components().size()+" components, "+actual.size()+" connected bundles");
    }
}
