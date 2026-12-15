// Presentation only. Plant identity and physical connections come from the graph.
export const layout = {
  collector: { x: 90, y: 290, width: 205, height: 110 },
  pit: { left: 350, right: 820, bottomLeft: 460, bottomRight: 710, top: 455, bottom: 660 },
  ground: { sideWidth: 105, floorDepth: 70 },
  buffer: { x: 150, y: 570, radius: 34, plannedVolumeM3: 15 },
  boiler: { x: 865, y: 285 },
  houses: { x: 1030, y: 360 },
  pipes: {
    pelletBuffer: [[900, 390], [900, 480], [150, 480], [150, 536]],
    solarBuffer: [[285, 365], [315, 365], [315, 500], [150, 500], [150, 536]],
    bufferLoad: [[184, 570], [220, 570], [220, 500], [335, 500], [335, 350], [835, 350], [835, 400]],
    directSolar: [[285, 330], [330, 330], [330, 205], [790, 205], [835, 400]],
    charge: [[285, 365], [330, 365], [380, 455]],
    chargeReturn: [[480, 650], [305, 650], [185, 415], [185, 395]],
    discharge: [[790, 455], [835, 400], [925, 400], [1065, 400]],
    return: [[1090, 430], [1090, 710], [690, 710], [690, 660]],
  },
} as const;
