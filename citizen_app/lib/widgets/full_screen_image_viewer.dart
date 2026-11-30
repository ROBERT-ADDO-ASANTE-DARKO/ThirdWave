// full_screen_image_viewer.dart — shared "tap photo to expand" viewer.
// Pinch-to-zoom/pan via Flutter's own InteractiveViewer (no new package).
// Tapping the dimmed area outside the photo closes it; the image itself
// is left to InteractiveViewer's own pan/zoom gestures, and a close
// button is always visible for discoverability.

import 'package:flutter/material.dart';

class FullScreenImageViewer extends StatelessWidget {
  final ImageProvider image;
  const FullScreenImageViewer({super.key, required this.image});

  static void show(BuildContext context, ImageProvider image) {
    Navigator.of(context).push(
      PageRouteBuilder(
        opaque: false,
        barrierColor: Colors.black87,
        pageBuilder: (context, _, __) => FullScreenImageViewer(image: image),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.transparent,
      body: Stack(
        children: [
          GestureDetector(
            behavior: HitTestBehavior.opaque,
            onTap: () => Navigator.of(context).pop(),
          ),
          Center(
            child: InteractiveViewer(
              minScale: 1,
              maxScale: 5,
              child: Image(image: image, fit: BoxFit.contain),
            ),
          ),
          Positioned(
            top: 8,
            right: 8,
            child: SafeArea(
              child: IconButton(
                icon: const Icon(Icons.close, color: Colors.white, size: 28),
                tooltip: 'Close',
                onPressed: () => Navigator.of(context).pop(),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

/// Wraps [child] (typically an Image) so tapping it opens a full-screen,
/// pinch-zoomable view of [image] -- same provider, just not clipped to
/// the thumbnail's bounds/fit. A small expand badge hints it's tappable.
class ExpandableImage extends StatelessWidget {
  final ImageProvider image;
  final Widget child;
  const ExpandableImage({super.key, required this.image, required this.child});

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: () => FullScreenImageViewer.show(context, image),
      child: Stack(
        children: [
          child,
          Positioned(
            right: 6,
            bottom: 6,
            child: Container(
              padding: const EdgeInsets.all(4),
              decoration: BoxDecoration(color: Colors.black.withValues(alpha: 0.55), borderRadius: BorderRadius.circular(8)),
              child: const Icon(Icons.zoom_in, color: Colors.white, size: 16),
            ),
          ),
        ],
      ),
    );
  }
}
