import React from 'react';

export const AmbientGlow: React.FC = () => {
  return (
    <div className="ambient-glow-layer" aria-hidden="true">
      <div className="aurora-orb aurora-orb-1" />
      <div className="aurora-orb aurora-orb-2" />
      <div className="aurora-orb aurora-orb-3" />
    </div>
  );
};
