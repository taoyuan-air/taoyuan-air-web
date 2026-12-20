'use client';

import { useEffect, useRef } from 'react';
import mapboxgl from 'mapbox-gl';
import type { FeatureCollection, Geometry } from 'geojson';
import 'mapbox-gl/dist/mapbox-gl.css';
import styles from './HistoricalPM25Map.module.css';
import { pm25Color, roundPm25 } from '@/lib/pm25Palette';

export type HistoryProperties = {
  cell_id: string; pm25: number; color: string; range: string;
  nearest_station_km: number; confidence_level: string; visible_area_m2: number;
};
export type HistoryGrid = FeatureCollection<Geometry, HistoryProperties> & {
  metadata: { timestamp: string; method: string; note: string; run_id: string };
};

// Stations in the historical PM2.5 dataset; coordinates match its station metadata.
const stations = [
  { name: '桃園', source: '環境部空品測站', coordinates: [121.3010, 24.9936] },
  { name: '大園', source: '環境部空品測站', coordinates: [121.2000, 25.0608] },
  { name: '觀音', source: '環境部空品測站', coordinates: [121.0820, 25.0354] },
  { name: '平鎮', source: '環境部空品測站', coordinates: [121.2039, 24.9533] },
  { name: '龍潭', source: '環境部空品測站', coordinates: [121.2164, 24.8633] },
  { name: '中壢', source: '環境部空品測站', coordinates: [121.2265, 24.9536] },
  { name: '新興國小', source: '桃園市環保局測站', coordinates: [121.2650, 25.0083] },
  { name: '內壢', source: '桃園市環保局測站', coordinates: [121.2590, 24.9677] },
  { name: '華亞科技園區', source: '桃園市環保局測站', coordinates: [121.3713, 25.0505] },
  { name: '觀音產業園區', source: '桃園市環保局測站', coordinates: [121.1181, 25.0525] },
  { name: '林口', source: '環境部空品測站（新北市）', coordinates: [121.36548982, 25.07798949], outsideTaoyuan: true },
  { name: '新莊', source: '環境部空品測站（新北市）', coordinates: [121.43250000, 25.03797200], outsideTaoyuan: true },
  { name: '土城', source: '環境部空品測站（新北市）', coordinates: [121.45186100, 24.98252800], outsideTaoyuan: true },
  { name: '板橋', source: '環境部空品測站（新北市）', coordinates: [121.45866700, 25.01297200], outsideTaoyuan: true },
  { name: '湖口', source: '環境部空品測站（新竹縣）', coordinates: [121.03886894, 24.90009696], outsideTaoyuan: true },
  { name: '新竹', source: '環境部空品測站（新竹市）', coordinates: [120.97236752, 24.80563560], outsideTaoyuan: true },
] satisfies { name: string; source: string; coordinates: [number, number]; outsideTaoyuan?: boolean }[];

export default function HistoricalPM25Map({ data }: { data: HistoryGrid | null }) {
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<mapboxgl.Map | null>(null);
  const gridPopup = useRef<mapboxgl.Popup | null>(null);
  const latest = useRef(data);
  const fitted = useRef(false);
  useEffect(() => { latest.current = data; }, [data]);

  useEffect(() => {
    if (!container.current || !process.env.NEXT_PUBLIC_MAPBOX_TOKEN) return;
    const instance = new mapboxgl.Map({
      container: container.current,
      accessToken: process.env.NEXT_PUBLIC_MAPBOX_TOKEN,
      style: 'mapbox://styles/mapbox/light-v11',
      attributionControl: false,
      center: [121.22, 24.99], zoom: 10.5, maxPitch: 0,
    });
    map.current = instance;
    instance.addControl(new mapboxgl.AttributionControl({ compact: true }), 'bottom-right');
    const markers = stations.map(station => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = `${styles.stationMarker} ${'outsideTaoyuan' in station && station.outsideTaoyuan ? styles.neighborStation : ''}`;
      button.title = `${station.source}：${station.name}`;
      button.setAttribute('aria-label', button.title);
      const label = document.createElement('span');
      label.className = styles.stationLabel;
      label.textContent = station.name;
      const pin = document.createElement('span');
      pin.className = styles.stationPin;
      pin.setAttribute('aria-hidden', 'true');
      pin.append(document.createElement('span'));
      button.append(label, pin);
      const content = document.createElement('div');
      content.className = styles.stationCard;
      const title = document.createElement('strong'); title.textContent = station.name;
      const source = document.createElement('div'); source.textContent = station.source;
      content.append(title, source);
      const popup = new mapboxgl.Popup({ offset: 18, className: styles.stationPopup }).setDOMContent(content);
      button.addEventListener('click', event => event.stopPropagation());
      return new mapboxgl.Marker({ element: button, anchor: 'bottom' })
        .setLngLat(station.coordinates).setPopup(popup).addTo(instance);
    });
    instance.on('load', () => {
      instance.addSource('history', { type: 'geojson', data: latest.current ?? { type: 'FeatureCollection', features: [] } });
      instance.addLayer({ id: 'history-fill', type: 'fill', source: 'history', paint: { 'fill-color': ['get', 'color'], 'fill-opacity': 0.53 } });
      instance.addLayer({ id: 'history-outline', type: 'line', source: 'history', paint: { 'line-color': ['get', 'color'], 'line-opacity': 0.24, 'line-width': 1 } });
      let hoveredCell = '';
      const showGridPopup = (event: mapboxgl.MapLayerMouseEvent, hover: boolean) => {
        const properties = event.features?.[0]?.properties;
        if (!properties || !latest.current) return;
        const cell = String(properties.cell_id);
        if (hover && hoveredCell === cell && gridPopup.current?.isOpen()) return;
        hoveredCell = hover ? cell : '';
        gridPopup.current?.remove();
        const card = document.createElement('div');
        card.className = styles.card;
        const heading = document.createElement('div'); heading.className = styles.heading;
        const dot = document.createElement('span'); dot.className = styles.dot; dot.style.background = pm25Color(Number(properties.pm25));
        const label = document.createElement('span'); label.textContent = 'PM';
        const subscript = document.createElement('sub'); subscript.textContent = '2.5'; label.append(subscript);
        const badge = document.createElement('span'); badge.className = styles.badge; badge.textContent = '小時推估';
        heading.append(dot, label, badge);
        const reading = document.createElement('div'); reading.className = styles.reading;
        const value = document.createElement('strong'); value.className = styles.value; value.textContent = roundPm25(Number(properties.pm25)).toFixed(1);
        const unit = document.createElement('span'); unit.className = styles.unit; unit.textContent = 'µg/m³'; reading.append(value, unit);
        const timestamp = document.createElement('time'); timestamp.className = styles.timestamp;
        timestamp.dateTime = latest.current.metadata.timestamp;
        timestamp.textContent = timestamp.dateTime.slice(0, 16).replaceAll('-', '/').replace('T', ' ');
        card.append(heading, reading, timestamp);
        gridPopup.current = new mapboxgl.Popup({ className: `${styles.popup} ${hover ? styles.hoverPopup : ''}`, maxWidth: '230px', closeButton: !hover, closeOnClick: !hover })
          .setLngLat(event.lngLat).setDOMContent(card).addTo(instance);
      };
      instance.on('mousemove', 'history-fill', event => showGridPopup(event, true));
      instance.on('click', 'history-fill', event => showGridPopup(event, false));
      instance.on('mouseenter', 'history-fill', () => { instance.getCanvas().style.cursor = 'pointer'; });
      instance.on('mouseleave', 'history-fill', () => {
        instance.getCanvas().style.cursor = '';
        if (hoveredCell) { gridPopup.current?.remove(); gridPopup.current = null; hoveredCell = ''; }
      });
    });
    const observer = new ResizeObserver(() => instance.resize()); observer.observe(container.current);
    return () => { observer.disconnect(); gridPopup.current?.remove(); gridPopup.current = null; markers.forEach(marker => marker.remove()); instance.remove(); map.current = null; fitted.current = false; };
  }, []);

  useEffect(() => {
    const instance = map.current;
    if (!instance) return;
    const update = () => {
      const source = instance.getSource('history') as mapboxgl.GeoJSONSource | undefined;
      if (!source) return;
      gridPopup.current?.remove(); gridPopup.current = null;
      source.setData(data ?? { type: 'FeatureCollection', features: [] });
      if (!data || fitted.current) return;
      // Frame the northern Taoyuan station network as in the reference view.
      instance.fitBounds([[121.10, 24.80], [121.30, 25.13]], { padding: 0, maxZoom: 12, duration: 0 });
      fitted.current = true;
    };
    if (instance.getSource('history')) update();
    else instance.once('load', update);
    return () => { instance.off('load', update); };
  }, [data]);

  if (!process.env.NEXT_PUBLIC_MAPBOX_TOKEN) return <div className={styles.mapError} role="alert">尚未設定 Mapbox 地圖金鑰。</div>;
  return <div ref={container} className={styles.map} style={{ height: '100%', width: '100%' }} aria-label="桃園歷史 PM2.5 三公里網格地圖" />;
}
