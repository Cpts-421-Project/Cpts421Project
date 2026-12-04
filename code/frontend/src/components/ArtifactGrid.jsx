import { Link } from 'react-router-dom';

const ArtifactCard = ({ artifact }) => {
    const firstValidImage = artifact.images?.find(
        (img) => img?.file_url && img.file_url.trim() !== ''
    );
    const thumbnail = firstValidImage
        ? firstValidImage.file_url
        : '/placeholder-artifact.svg';
    const geoLocation = artifact.findspot || artifact.production_location;

    return (
        <Link
            to={`/objects/${artifact.id}`}
            className="block group rounded-lg focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
        >
            <div className="bg-white rounded-lg shadow-sm border border-gray-200 overflow-hidden hover:shadow-md hover:border-gray-300 transition h-full flex flex-col">
                <div className="bg-gray-100 overflow-hidden">
                    <img
                        src={thumbnail}
                        alt={artifact.object_type}
                        loading="lazy"
                        decoding="async"
                        className="w-full h-48 object-cover group-hover:opacity-90 transition-opacity"
                        referrerPolicy="no-referrer"
                        onError={(e) => {
                            e.target.onerror = null;
                            e.target.src = '/placeholder-artifact.svg';
                        }}
                    />
                </div>
                <div className="p-4 flex-1 flex flex-col">
                    <h3 className="font-semibold text-base text-gray-900 mb-1 group-hover:text-blue-600 transition-colors line-clamp-2">
                        {artifact.object_type}
                    </h3>
                    <p className="text-sm text-gray-500 mb-2">{artifact.date_display}</p>
                    {geoLocation && (
                        <p className="text-xs text-gray-600 truncate mb-1" title={geoLocation}>
                            <span className="font-medium text-gray-700">Location:</span> {geoLocation}
                        </p>
                    )}
                    {artifact.present_location && (
                        <p className="text-xs text-gray-500 truncate mb-1" title={artifact.present_location}>
                            <span className="font-medium text-gray-600">Collection:</span> {artifact.present_location}
                        </p>
                    )}
                    {artifact.material && (
                        <p className="text-xs text-gray-500 truncate mb-2" title={artifact.material}>
                            <span className="font-medium text-gray-600">Material:</span> {artifact.material}
                        </p>
                    )}
                    {artifact.tags && artifact.tags.length > 0 && (
                        <div className="flex flex-wrap gap-1 mt-auto pt-2">
                            {artifact.tags.slice(0, 3).map((tag) => (
                                <span
                                    key={tag}
                                    className="inline-block px-2 py-0.5 text-xs font-medium bg-blue-50 text-blue-700 rounded-full border border-blue-100"
                                >
                                    {tag}
                                </span>
                            ))}
                            {artifact.tags.length > 3 && (
                                <span className="inline-block px-1.5 py-0.5 text-xs text-gray-500">
                                    +{artifact.tags.length - 3}
                                </span>
                            )}
                        </div>
                    )}
                </div>
            </div>
        </Link>
    );
};

const ArtifactGrid = ({ artifacts, loading, error }) => {
    if (loading) {
        return (
            <div className="space-y-6 p-4">
                <div className="flex flex-col items-center justify-center gap-3 py-4 text-center">
                    <progress aria-label="Loading artifacts" className="loading-spinner" />
                    <p className="text-sm font-medium text-gray-600">Loading artifacts...</p>
                </div>
                <div aria-hidden="true" className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-6">
                    {[1, 2, 3, 4].map((slot) => (
                        <div
                            key={slot}
                            className="bg-white rounded-lg shadow-sm border border-gray-200 overflow-hidden motion-safe:animate-pulse"
                        >
                            <div className="h-48 bg-gray-200" />
                            <div className="p-4 space-y-2.5">
                                <div className="h-4 bg-gray-200 rounded w-3/4" />
                                <div className="h-3 bg-gray-100 rounded w-1/2" />
                                <div className="h-3 bg-gray-100 rounded w-2/3" />
                            </div>
                        </div>
                    ))}
                </div>
            </div>
        );
    }
    if (error) {
        return (
            <div role="alert" className="p-8 text-center rounded-lg bg-red-50 border border-red-200 text-sm text-red-800">
                Error loading artifacts.
            </div>
        );
    }
    if (!artifacts || artifacts.length === 0) {
        return (
            <div className="p-8 text-center rounded-lg bg-white border border-gray-200 text-sm text-gray-500">
                No artifacts found.
            </div>
        );
    }

    return (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-6 p-4">
            {artifacts.map((artifact) => (
                <ArtifactCard key={artifact.id} artifact={artifact} />
            ))}
        </div>
    );
};

export default ArtifactGrid;
