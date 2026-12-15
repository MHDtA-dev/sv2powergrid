package org.patryk3211.powergrid;
import net.minecraft.resources.ResourceLocation;
public class PowerGrid {
    public static final org.slf4j.Logger LOGGER = org.slf4j.LoggerFactory.getLogger("verification");
    public static ResourceLocation asResource(String path) { return new ResourceLocation("powergrid",path); }
    public static ResourceLocation texture(String path) { return asResource("textures/"+path+".png"); }
}
