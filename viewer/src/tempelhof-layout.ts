import { port, route } from './geometry';
// Presentation only. Roles and source ownership are supplied by the saved graph.
const buffer = { x: 965, y: 380, width: 52, height: 130, plannedVolumeM3: 15 };
const collector = { x: 90, y: 290, width: 205, height: 110 };
const boiler = { x: 865, y: 370, width:82, height:115 };
const houses = { x: 1080, y: 400, width:125, height:83 };
const pit = { left: 350, right: 820, bottomLeft: 460, bottomRight: 710, top: 455, bottom: 660 };
const solarHot = port(collector,[.942,.36]), solarCold = port(collector,[.46,100/110]);
const pitHot = [790,455] as const, pitCold = [690,660] as const;
const junction = [1040,340] as const;
export const layout = {
  collector, pit, junction, ground: { sideWidth:105, floorDepth:70 }, buffer, boiler, houses,
  pipes: {
    boilerNetwork: route(port(boiler,[1,.12]),junction,[[1030,383.8],[1030,340]]),
    pelletBuffer: route(port(boiler,[1,.25]),port(buffer,[0,.15])),
    solarBuffer: route(solarHot,port(buffer,[0,.15]),[[325,315],[955,315]]),
    bufferLoad: route(port(buffer,[1,.15]),junction,[[1040,399.5]]),
    directSolar: route(solarHot,junction,[[325,185],[1230,185],[1230,340]]),
    charge: route(solarHot,[380,455],[[315,329.6],[315,450]]),
    chargeReturn: route([480,650],solarCold,[[305,650],[305,410],[184.3,410]]),
    discharge: route(pitHot,port(houses,[0,.48]),[[840,455],[840,340],junction,[1040,439.84]]),
    network: route(junction,port(houses,[0,.48]),[[1040,439.84]]),
    return: route(port(houses,[.8,1]),pitCold,[[1180,700],[690,700]]),
  },
} as const;
