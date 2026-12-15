import com.google.gson.*;
import java.nio.file.*;
import java.util.*;
import org.patryk3211.powergrid.electricity.sim.*;
import org.patryk3211.powergrid.electricity.sim.node.*;
import org.patryk3211.powergrid.electricity.sim.special.RelaySwitchWire;

/** Offline verification only. Each case is a mapped board and a sequence of drive/expect pairs. */
public class NetworkCheck {
    final ElectricalNetwork network = new ElectricalNetwork(false);
    final Map<String,FloatingNode> junctions = new HashMap<>();
    final Map<String,VoltageSourceCoupling> sources = new HashMap<>();
    final Map<String,FloatingNode> outputs = new HashMap<>();
    final double supply;

    FloatingNode node() {
        var n = new FloatingNode();
        network.addNode(n);
        return n;
    }

    NetworkCheck(JsonObject board) {
        supply = board.getAsJsonObject("metrics").get("supply_voltage").getAsDouble();
        for (var element : board.getAsJsonArray("parts")) {
            var p = element.getAsJsonObject();
            var ids = p.getAsJsonArray("nets");
            var pads = new FloatingNode[ids.size()];
            if (p.get("kind").getAsString().equals("via")) continue;
            for (int i=0; i<pads.length; i++) {
                pads[i] = node();
                var junction = junctions.computeIfAbsent(ids.get(i).getAsString(), k -> node());
                network.addWire(new ElectricWire(.002f, pads[i], junction));
            }
            if (p.get("kind").getAsString().equals("test_lead")) {
                // A specified bench lead per connector to an external star junction.
                network.addWire(new ElectricWire(.05f,pads[0],pads[1]));
            } else if (p.get("kind").getAsString().endsWith("relay")) {
                boolean polar = p.get("kind").getAsString().equals("polar_relay");
                float pickup = polar ? .2f : .1f;
                var coil = new ElectricWire(polar ? 30f : 120f,pads[0],pads[1]);
                network.addWire(coil);
                network.addWire(new RelaySwitchWire(.05f,pads[3],pads[2],true,coil,pickup,pickup*.9f,true,polar));
                network.addWire(new RelaySwitchWire(.05f,pads[3],pads[4],false,coil,pickup,pickup*.9f,false,polar));
            } else {
                var label = p.get("label").getAsString();
                if (p.get("group").getAsString().equals("output")) {
                    outputs.put(label,pads[0]);
                } else {
                    var source = new VoltageSourceCoupling(pads[0],null,0f,label.equals("VCC")?(float)supply:label.equals("VMID")?(float)supply/2:0f);
                    network.addNode(source);
                    sources.put(label,source);
                }
            }
        }
    }

    void check(JsonArray sequence) {
        for (var step : sequence) {
            var pair = step.getAsJsonArray();
            for (var e : pair.get(0).getAsJsonObject().entrySet())
                sources.get(e.getKey()).setVoltage(e.getValue().getAsInt()*supply);
            for (int i=0; i<16; i++) network.calculate(1);
            for (var e : pair.get(1).getAsJsonObject().entrySet()) {
                double value = outputs.get(e.getKey()).getVoltage();
                boolean high = e.getValue().getAsInt()==1;
                if (!(high ? value>12 && value<=supply+.01 : Math.abs(value)<1))
                    throw new AssertionError(e.getKey()+" at "+value+" V, expected "+e.getValue()+" in "+step);
            }
        }
    }
    public static void main(String[] args) throws Exception {
        var cases = JsonParser.parseString(Files.readString(Path.of(args[0]))).getAsJsonArray();
        for (var item : cases) {
            var c = item.getAsJsonObject();
            try {
                new NetworkCheck(c.getAsJsonObject("board")).check(c.getAsJsonArray("sequence"));
            } catch (Throwable failure) {
                throw new AssertionError(c.get("name").getAsString(),failure);
            }
        }
        System.out.println("Verified "+cases.size()+" relay network cases");
    }
}
