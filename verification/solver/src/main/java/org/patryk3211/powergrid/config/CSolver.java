package org.patryk3211.powergrid.config;
import org.patryk3211.powergrid.electricity.sim.ElectricalNetwork;
import org.patryk3211.powergrid.electricity.sim.solver.*;
public class CSolver {
    public enum SolverBackend {
        JAVA;
        public boolean isSupported() { return true; }
        public IMNA create(ElectricalNetwork net) { return new JavaMNA(net); }
    }
}
