import React, { useState, useEffect } from 'react';
import { geoMercator, type GeoProjection } from 'd3-geo';
import { feature } from 'topojson-client';
import type { Topology } from 'topojson-specification';
import type { Feature, FeatureCollection, GeometryObject } from 'geojson';
import { MAP_CONFIG } from '../../utils/mapUtils';
import GeoMap from './GeoMap';
import './RegionMap.css';

interface RegionMapProps {
  country: string;
  mapName: string;
}

const RegionMap: React.FC<RegionMapProps> = ({ country, mapName }) => {
  const config = MAP_CONFIG[country];
  const [geoData, setGeoData] = useState<Topology | null>(null);
  const [projection, setProjection] = useState<GeoProjection | null>(null);
  const [features, setFeatures] = useState<Feature[]>([]);
  const [panOffset, setPanOffset] = useState<[number, number]>([0, 0]);
  const [zoom, setZoom] = useState(1);
  const [error, setError] = useState(false);
  const [loading, setLoading] = useState(true);

  const handleZoomIn = () => {
    if (zoom >= 5) return;
    setZoom(z => Math.min(z * 1.2, 5));
  };

  const handleZoomOut = () => {
    if (zoom <= 0.2) return;
    setZoom(z => Math.max(z / 1.2, 0.2));
  };

  const handleReset = () => {
    setZoom(1);
    setPanOffset([0, 0]);
  };

  const highlightedRegion = mapName;

  useEffect(() => {
    if (!config) return;

    setLoading(true);
    setError(false);
    setPanOffset([0, 0]);
    setZoom(1);

    fetch(config.url)
      .then(res => {
        if (!res.ok) throw new Error('Map load failed');
        return res.json();
      })
      .then(data => {
        setGeoData(data);

        try {
          const objectName = Object.keys(data.objects)[0] as string;
          const geoObject = data.objects[objectName];
          const collection = feature(data, geoObject) as unknown as FeatureCollection<GeometryObject>;
          setFeatures(collection.features as Feature[]);

          const targetFeature = collection.features.find((f: Feature) =>
            f.properties?.name === highlightedRegion ||
            f.properties?.['hc-key'] === highlightedRegion ||
            f.properties?.['hc-a2'] === highlightedRegion ||
            f.properties?.['alt-name']?.includes(highlightedRegion)
          );

          const newProjection = geoMercator();

          if (targetFeature) {
            newProjection.fitExtent([[100, 50], [700, 350]], targetFeature);
          } else {
            newProjection.fitSize([800, 400], feature(data, geoObject) as unknown as FeatureCollection);
          }

          setProjection(() => newProjection);
        } catch (e) {
          setError(true);
        }

        setLoading(false);
      })
      .catch(() => {
        setError(true);
        setLoading(false);
      });
  }, [country, config, highlightedRegion]);

  if (!config) return null;

  return (
    <div className={`RegionMap ${loading ? 'RegionMap_loading' : ''} ${error ? 'RegionMap_error' : ''}`}>
      {loading && <div className="RegionMap-Loader"></div>}
      {!loading && !error && geoData && projection && features.length > 0 && (
        <>
          <div className="RegionMap-Controls">
            <button
              className="RegionMap-ControlButton"
              onClick={handleZoomIn}
              aria-label="Zoom in"
            >
              +
            </button>
            <button
              className="RegionMap-ControlButton"
              onClick={handleReset}
              aria-label="Reset zoom"
              title="Reset"
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="12" cy="12" r="10" />
                <circle cx="12" cy="12" r="3" />
              </svg>
            </button>
            <button
              className="RegionMap-ControlButton"
              onClick={handleZoomOut}
              aria-label="Zoom out"
            >
              −
            </button>
          </div>
          <GeoMap
            features={features}
            projection={projection}
            width={800}
            height={400}
            highlightedRegion={highlightedRegion}
            zoom={zoom}
            panOffset={panOffset}
            onPan={setPanOffset}
            className="RegionMap-Canvas"
          />
        </>
      )}
      {error && <div className="RegionMap-Fallback">🗺️</div>}
    </div>
  );
};

export default React.memo(RegionMap);
