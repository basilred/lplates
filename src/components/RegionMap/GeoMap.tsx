import React, { useRef, useCallback } from 'react';
import { geoPath, type GeoProjection } from 'd3-geo';
import type { Feature } from 'geojson';

interface GeoMapProps {
  features: Feature[];
  projection: GeoProjection;
  width: number;
  height: number;
  highlightedRegion: string;
  zoom: number;
  panOffset: [number, number];
  onPan: (offset: [number, number]) => void;
  className?: string;
}

const GeoMap: React.FC<GeoMapProps> = ({
  features,
  projection,
  width,
  height,
  highlightedRegion,
  zoom,
  panOffset,
  onPan,
  className,
}) => {
  const pathGen = useRef(geoPath().projection(projection));
  const isDragging = useRef(false);
  const dragStart = useRef<{ x: number; y: number; panX: number; panY: number }>({
    x: 0, y: 0, panX: 0, panY: 0,
  });
  const [cursor, setCursor] = React.useState('grab');

  pathGen.current = geoPath().projection(projection);

  const handleMouseDown = useCallback(
    (e: React.MouseEvent) => {
      isDragging.current = true;
      setCursor('grabbing');
      dragStart.current = {
        x: e.clientX,
        y: e.clientY,
        panX: panOffset[0],
        panY: panOffset[1],
      };

      const handleMouseMove = (ev: MouseEvent) => {
        if (!isDragging.current) return;
        const dx = ev.clientX - dragStart.current.x;
        const dy = ev.clientY - dragStart.current.y;
        onPan([dragStart.current.panX + dx, dragStart.current.panY + dy]);
      };

      const handleMouseUp = () => {
        isDragging.current = false;
        setCursor('grab');
        window.removeEventListener('mousemove', handleMouseMove);
        window.removeEventListener('mouseup', handleMouseUp);
      };

      window.addEventListener('mousemove', handleMouseMove);
      window.addEventListener('mouseup', handleMouseUp);
    },
    [panOffset, onPan],
  );

  const transform =
    zoom === 1 && panOffset[0] === 0 && panOffset[1] === 0
      ? undefined
      : `translate(${width / 2 + panOffset[0]}, ${height / 2 + panOffset[1]}) scale(${zoom}) translate(${-width / 2}, ${-height / 2})`;

  return (
    <svg
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      className={className}
      style={{ cursor }}
      onMouseDown={handleMouseDown}
    >
      <g transform={transform}>
        {features.map((feature, i) => {
          const isHighlighted =
            feature.properties?.name === highlightedRegion ||
            feature.properties?.['hc-key'] === highlightedRegion ||
            feature.properties?.['hc-a2'] === highlightedRegion ||
            feature.properties?.['alt-name']?.includes(highlightedRegion);

          return (
            <path
              key={i}
              d={pathGen.current(feature) ?? ''}
              className={`RegionMap-Geography ${isHighlighted ? 'RegionMap-Geography_highlighted' : ''}`}
            />
          );
        })}
      </g>
    </svg>
  );
};

export default GeoMap;
